// Orbit display helper. Independently implemented against macOS system APIs.
// The CGVirtualDisplay selectors below are private Apple interfaces, resolved at runtime.
#import <Cocoa/Cocoa.h>
#import <ApplicationServices/ApplicationServices.h>
#import <CoreGraphics/CoreGraphics.h>
#import <dlfcn.h>
#import <signal.h>
#import <unistd.h>
#import <poll.h>

@interface NSObject (OrbitPrivateDisplaySelectors)
- (id)initWithDescriptor:(id)descriptor;
- (id)initWithWidth:(NSUInteger)width height:(NSUInteger)height refreshRate:(double)rate;
- (BOOL)applySettings:(id)settings;
- (unsigned int)displayID;
- (void)setDispatchQueue:(dispatch_queue_t)queue;
- (void)setSizeInMillimeters:(CGSize)size;
@end

static NSMutableDictionary<NSNumber *,id> *owned;
static NSFileHandle *input;
static NSMutableData *buffer;
static BOOL exiting=NO;
static CGPoint restoreCursor;
static BOOL cursorMoved=NO;
static dispatch_source_t sigtermSource,sigintSource;

static void emit(NSDictionary *value) {
 NSData *data=[NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
 if(data){fwrite(data.bytes,1,data.length,stdout);fputc('\n',stdout);fflush(stdout);}
}
static NSDictionary *failure(NSString *message){return @{ @"ok":@NO,@"error":message};}
typedef CGError (*OrbitEnableDisplay)(CGDisplayConfigRef,CGDirectDisplayID,bool);
typedef CGError (*OrbitDisplayList)(uint32_t,CGDirectDisplayID *,uint32_t *);
static NSTask *watchdogTask;
static NSPipe *watchdogInput;
static NSArray *restoreRecords;
static double offDeadline=0;
static OrbitEnableDisplay enableSymbol(void){return (OrbitEnableDisplay)dlsym(RTLD_DEFAULT,"CGSConfigureDisplayEnabled");}
static NSArray *allDisplayIds(void){OrbitDisplayList get=(OrbitDisplayList)dlsym(RTLD_DEFAULT,"CGSGetDisplayList");CGDirectDisplayID ids[32];uint32_t count=0;if(!get||get(32,ids,&count)!=kCGErrorSuccess)return @[];NSMutableArray *result=[NSMutableArray array];for(unsigned i=0;i<count;i++)[result addObject:@(ids[i])];return result;}
static NSDictionary *displayIdentity(CGDirectDisplayID display){return @{@"id":@(display),@"vendor":@(CGDisplayVendorNumber(display)),@"model":@(CGDisplayModelNumber(display)),@"serial":@(CGDisplaySerialNumber(display))};}
static BOOL sameHardware(NSDictionary *a,NSDictionary *b){return [a[@"vendor"] isEqual:b[@"vendor"]]&&[a[@"model"] isEqual:b[@"model"]]&&[a[@"serial"] isEqual:b[@"serial"]];}
static CGDirectDisplayID resolveRestore(NSDictionary *record){NSArray *ids=allDisplayIds();for(NSNumber *candidate in ids)if(sameHardware(record,displayIdentity(candidate.unsignedIntValue)))return candidate.unsignedIntValue;
 // The private list retains disabled outputs while public hardware properties may disappear.
 NSNumber *original=record[@"id"];if([ids containsObject:original]){NSDictionary *current=displayIdentity(original.unsignedIntValue);unsigned v=[current[@"vendor"] unsignedIntValue];if(v==0||v==UINT32_MAX)return original.unsignedIntValue;}return 0;}
static BOOL setDisplayEnabled(CGDirectDisplayID display,BOOL enabled){OrbitEnableDisplay set=enableSymbol();if(!set||!display)return NO;CGDisplayConfigRef config=NULL;if(CGBeginDisplayConfiguration(&config)!=kCGErrorSuccess)return NO;if(set(config,display,enabled)!=kCGErrorSuccess){CGCancelDisplayConfiguration(config);return NO;}return CGCompleteDisplayConfiguration(config,kCGConfigurePermanently)==kCGErrorSuccess;}
static BOOL restoreDisplays(NSArray *records){BOOL success=YES;for(NSDictionary *record in records){CGDirectDisplayID display=resolveRestore(record);success=setDisplayEnabled(display,YES)&&success;}return success;}
static int watchdogMain(void){@autoreleasepool{
 char *line=NULL;size_t capacity=0;ssize_t length=getline(&line,&capacity,stdin);if(length<=0||length>16384){free(line);return 2;}NSData *data=[NSData dataWithBytes:line length:(NSUInteger)length];free(line);NSDictionary *config=[NSJSONSerialization JSONObjectWithData:data options:0 error:nil];NSArray *records=config[@"records"];double seconds=[config[@"seconds"] doubleValue];
 if(![records isKindOfClass:NSArray.class]||records.count<1||records.count>2||seconds<1||seconds>15)return 2;
 for(NSDictionary *record in records)if(!sameHardware(record,displayIdentity([record[@"id"] unsignedIntValue])))return 2;
 puts("READY");fflush(stdout);struct pollfd fd={.fd=STDIN_FILENO,.events=POLLIN|POLLHUP};poll(&fd,1,(int)(seconds*1000));
 // A closed pipe, a deadline, or an explicit restore command all enable the original displays.
 BOOL restored=NO;for(int attempt=0;attempt<5&&!restored;attempt++){restored=restoreDisplays(records);if(!restored)usleep(200000);}return restored?0:3;
}}
static void restoreNow(void){if(restoreRecords)restoreDisplays(restoreRecords);if(watchdogInput){@try{[watchdogInput.fileHandleForWriting closeFile];}@catch(NSException *exception){}}restoreRecords=nil;watchdogInput=nil;watchdogTask=nil;offDeadline=0;}
static NSDictionary *mainDisplayOff(NSDictionary *request){
 if(!enableSymbol())return failure(@"macOS does not expose display switching on this system.");
 if([request[@"enabled"] isEqual:@NO]){restoreNow();return @{@"ok":@YES,@"restoring":@YES};}
 if(watchdogTask.running)return failure(@"A display-off preview is already running.");
 if(!owned.count)return failure(@"Create an Orbit virtual display before turning off your main display.");
 CGDirectDisplayID main=CGMainDisplayID();if(owned[@(main)]||CGDisplayVendorNumber(main)==0x4f52)return failure(@"The main display is already virtual.");
 double seconds=request[@"durationSeconds"]?[request[@"durationSeconds"] doubleValue]:15;if(!isfinite(seconds)||seconds<1||seconds>15)return failure(@"Choose a preview duration from 1 to 15 seconds.");
 NSDictionary *record=displayIdentity(main);restoreRecords=@[record];watchdogInput=[NSPipe pipe];NSPipe *output=[NSPipe pipe];watchdogTask=[[NSTask alloc] init];watchdogTask.executableURL=[NSURL fileURLWithPath:NSBundle.mainBundle.executablePath];watchdogTask.arguments=@[@"--restore-watchdog"];watchdogTask.standardInput=watchdogInput;watchdogTask.standardOutput=output;watchdogTask.standardError=[NSFileHandle fileHandleWithStandardError];
 NSError *error=nil;if(![watchdogTask launchAndReturnError:&error]){restoreNow();return failure(@"The independent display restoration watchdog could not start.");}
 NSData *settings=[NSJSONSerialization dataWithJSONObject:@{@"records":restoreRecords,@"seconds":@(seconds)} options:0 error:nil];[watchdogInput.fileHandleForWriting writeData:settings];[watchdogInput.fileHandleForWriting writeData:[@"\n" dataUsingEncoding:NSUTF8StringEncoding]];
 struct pollfd ready={.fd=output.fileHandleForReading.fileDescriptor,.events=POLLIN};if(poll(&ready,1,2000)<=0){restoreNow();return failure(@"The display restoration watchdog did not become ready.");}
 NSData *ack=[output.fileHandleForReading readDataOfLength:6];if(![[[NSString alloc]initWithData:ack encoding:NSUTF8StringEncoding] isEqualToString:@"READY\n"]){restoreNow();return failure(@"The display restoration watchdog rejected this display.");}
 if(!setDisplayEnabled(main,NO)){restoreNow();return failure(@"macOS rejected switching off the main display.");}
 offDeadline=NSDate.date.timeIntervalSince1970+seconds;
 return @{@"ok":@YES,@"displayId":@(main),@"durationSeconds":@(seconds),@"restoresAutomatically":@YES,@"restoreDeadline":@(offDeadline),@"watchdogPid":@(watchdogTask.processIdentifier)};
}
static NSDictionary *bounds(CGRect b){return @{@"x":@(b.origin.x),@"y":@(b.origin.y),@"width":@(b.size.width),@"height":@(b.size.height)};}
static NSDictionary *permissions(void){return @{@"accessibility":@((BOOL)AXIsProcessTrusted()),@"postEvents":@(CGPreflightPostEventAccess()),@"screenCapture":@(CGPreflightScreenCaptureAccess())};}
static NSDictionary *modeInfo(CGDisplayModeRef mode){if(!mode)return @{};return @{@"width":@(CGDisplayModeGetWidth(mode)),@"height":@(CGDisplayModeGetHeight(mode)),@"pixelWidth":@(CGDisplayModeGetPixelWidth(mode)),@"pixelHeight":@(CGDisplayModeGetPixelHeight(mode)),@"refreshRate":@(CGDisplayModeGetRefreshRate(mode))};}
static NSDictionary *freshDisplayMode(CGDirectDisplayID display) {
 NSTask *task=[[NSTask alloc]init];NSPipe *output=[NSPipe pipe];task.executableURL=[NSURL fileURLWithPath:NSBundle.mainBundle.executablePath];task.arguments=@[@"--display-mode",[@(display) stringValue]];task.standardOutput=output;task.standardError=[NSFileHandle fileHandleWithStandardError];NSError *error=nil;if(![task launchAndReturnError:&error])return @{};
 struct pollfd ready={.fd=output.fileHandleForReading.fileDescriptor,.events=POLLIN|POLLHUP};if(poll(&ready,1,1500)<=0){[task terminate];return @{};}
 NSData *data=output.fileHandleForReading.availableData;NSDictionary *result=[NSJSONSerialization JSONObjectWithData:data options:0 error:nil];return [result isKindOfClass:NSDictionary.class]?result:@{};
}
static NSDictionary *status(void){
 CGDirectDisplayID ids[32];uint32_t count=0;CGError error=CGGetOnlineDisplayList(32,ids,&count);NSMutableArray *displays=[NSMutableArray array];
 if(error==kCGErrorSuccess)for(unsigned i=0;i<count;i++){
  CGDirectDisplayID d=ids[i];CGDisplayModeRef mode=CGDisplayCopyDisplayMode(d);
  NSString *name=owned[@(d)]?@"Orbit Virtual Display":@"Display";
  for(NSScreen *screen in [NSScreen screens])if([screen.deviceDescription[@"NSScreenNumber"] unsignedIntValue]==d)if(screen.localizedName.length)name=screen.localizedName;
  [displays addObject:@{@"id":@(d),@"name":name,@"owned":@((BOOL)(owned[@(d)]!=nil)),@"active":@((BOOL)(CGDisplayIsActive(d)==1)),@"main":@((BOOL)(CGDisplayIsMain(d)==1)),@"builtIn":@((BOOL)(CGDisplayIsBuiltin(d)==1)),@"rotation":@(CGDisplayRotation(d)),@"bounds":bounds(CGDisplayBounds(d)),@"mode":mode?modeInfo(mode):(owned[@(d)]?freshDisplayMode(d):@{})}];if(mode)CGDisplayModeRelease(mode);
 }
 BOOL virtualAPI=NSClassFromString(@"CGVirtualDisplay")&&NSClassFromString(@"CGVirtualDisplayDescriptor")&&NSClassFromString(@"CGVirtualDisplaySettings")&&NSClassFromString(@"CGVirtualDisplayMode");
 return @{@"ok":@YES,@"platform":@"macos",@"mainDisplayOffActive":@((BOOL)watchdogTask.running),@"restoreDeadline":@(offDeadline),@"displays":displays,@"permissions":permissions(),@"capabilities":@{@"status":@YES,@"wiggle":@(CGPreflightPostEventAccess()),@"createVirtual":@(virtualAPI),@"virtualDisplayAPIAvailable":@(virtualAPI),@"virtualDisplayStatus":@"Virtual displays are temporary and removed when Orbit closes.",@"removeVirtual":@YES,@"virtualOnly":@NO,@"mainDisplayOff":@((BOOL)(enableSymbol()!=NULL)),@"maxDisplayOffSeconds":@15,@"maxVirtualDisplays":@1,@"maxRequestedWidth":@3840,@"maxRequestedHeight":@2160,@"maxRequestedRefreshRate":@240},@"refreshNote":@"Refresh rate is the configured display mode, not measured stream frame rate."};
}
static void cleanup(void){if(exiting)return;exiting=YES;input.readabilityHandler=nil;if(cursorMoved)CGWarpMouseCursorPosition(restoreCursor);restoreNow();[owned removeAllObjects];[NSApp terminate:nil];exit(0);}
static NSDictionary *wiggle(NSDictionary *request){
 if(!CGPreflightPostEventAccess())return failure(@"Allow Orbit Display under Privacy & Security → Accessibility before moving the pointer.");
 double distance=request[@"distance"]?[request[@"distance"] doubleValue]:12;
 double duration=request[@"durationMs"]?[request[@"durationMs"] doubleValue]:400;
 if(!isfinite(distance)||!isfinite(duration)||distance<1||distance>30||duration<100||duration>1000)return failure(@"Choose a distance from 1–30 pixels and a duration from 100–1000 ms.");
 CGEventRef event=CGEventCreate(NULL);if(!event)return failure(@"The current pointer position is unavailable.");restoreCursor=CGEventGetLocation(event);CFRelease(event);cursorMoved=YES;
 CGDirectDisplayID current=CGMainDisplayID();uint32_t count=0;CGGetDisplaysWithPoint(restoreCursor,1,&current,&count);CGRect screen=CGDisplayBounds(current);BOOL moved=NO;
 for(int i=0;i<12;i++){
  double phase=(double)i/12*2*M_PI;CGPoint p=CGPointMake(fmin(CGRectGetMaxX(screen)-1,fmax(CGRectGetMinX(screen),restoreCursor.x+distance*sin(phase))),fmin(CGRectGetMaxY(screen)-1,fmax(CGRectGetMinY(screen),restoreCursor.y+distance*(cos(phase)-1))));
  if(CGWarpMouseCursorPosition(p)!=kCGErrorSuccess){CGWarpMouseCursorPosition(restoreCursor);cursorMoved=NO;return failure(@"macOS rejected pointer movement.");}
  CGEventRef actual=CGEventCreate(NULL);if(actual){CGPoint now=CGEventGetLocation(actual);moved=moved||hypot(now.x-restoreCursor.x,now.y-restoreCursor.y)>1;CFRelease(actual);}usleep((useconds_t)(duration*1000/12));
 }
 CGWarpMouseCursorPosition(restoreCursor);usleep(30000);cursorMoved=NO;CGEventRef actual=CGEventCreate(NULL);CGPoint end=actual?CGEventGetLocation(actual):CGPointMake(NAN,NAN);if(actual)CFRelease(actual);
 return @{@"ok":@(moved),@"moved":@(moved),@"restored":@((BOOL)(hypot(end.x-restoreCursor.x,end.y-restoreCursor.y)<2)),@"durationMs":@(duration),@"distance":@(distance)};
}
static NSDictionary *createVirtual(NSDictionary *request){
 if(owned.count>=1)return failure(@"Remove the current Orbit virtual display before creating another.");
 NSInteger width=request[@"width"]?[request[@"width"] integerValue]:2560,height=request[@"height"]?[request[@"height"] integerValue]:1440;
 double refresh=request[@"refreshRate"]?[request[@"refreshRate"] doubleValue]:60;
 if(width<640||width>3840||height<480||height>2160||!isfinite(refresh)||refresh<24||refresh>240)return failure(@"Choose 640–3840 × 480–2160 pixels and 24–240 Hz.");
 Class descriptorClass=NSClassFromString(@"CGVirtualDisplayDescriptor"),displayClass=NSClassFromString(@"CGVirtualDisplay"),settingsClass=NSClassFromString(@"CGVirtualDisplaySettings"),modeClass=NSClassFromString(@"CGVirtualDisplayMode");
 if(!descriptorClass||!displayClass||!settingsClass||!modeClass)return failure(@"This macOS version does not provide the virtual display API.");
 id descriptor=[[descriptorClass alloc] init];[descriptor setDispatchQueue:dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0)];
 [descriptor setValue:@"Orbit Virtual Display" forKey:@"name"];[descriptor setValue:@(width) forKey:@"maxPixelsWide"];[descriptor setValue:@(height) forKey:@"maxPixelsHigh"];
 [descriptor setValue:@0x4F52 forKey:@"vendorID"];[descriptor setValue:@0x4254 forKey:@"productID"];[descriptor setValue:@(arc4random_uniform(0x7ffffffe)+1) forKey:@"serialNum"];
 [descriptor setSizeInMillimeters:CGSizeMake(width*25.4/110,height*25.4/110)];
 id display=[[displayClass alloc] initWithDescriptor:descriptor];if(!display)return failure(@"macOS could not create the virtual display.");
 id mode=[[modeClass alloc] initWithWidth:(NSUInteger)width height:(NSUInteger)height refreshRate:refresh];id settings=[[settingsClass alloc] init];[settings setValue:@0 forKey:@"hiDPI"];[settings setValue:@[mode] forKey:@"modes"];
 if(![display applySettings:settings])return failure(@"macOS rejected the requested virtual display mode.");
 CGDirectDisplayID displayId=[display displayID];owned[@(displayId)]=display;
 // Leave the OS arrangement untouched; display reconfiguration can prevent private-display teardown.
 for(int attempt=0;attempt<20&&CGDisplayIsOnline(displayId)!=1;attempt++)usleep(50000);
 if(CGDisplayIsOnline(displayId)!=1){[owned removeObjectForKey:@(displayId)];return failure(@"macOS did not bring the virtual display online.");}
 CGDisplayModeRef actual=CGDisplayCopyDisplayMode(displayId);NSDictionary *actualMode=actual?modeInfo(actual):freshDisplayMode(displayId);if(actual)CGDisplayModeRelease(actual);
 return @{@"ok":@YES,@"displayId":@(displayId),@"requested":@{@"width":@(width),@"height":@(height),@"refreshRate":@(refresh)},@"mode":actualMode,@"modeVerified":@((BOOL)(actualMode.count>0)),@"layoutManagedByMacOS":@YES,@"streamFPSVerified":@NO};
}
static NSDictionary *handle(NSDictionary *request){
 NSString *operation=request[@"action"]?:request[@"op"];
 if(![operation isKindOfClass:NSString.class])return failure(@"An operation is required.");
 if([operation isEqualToString:@"status"])return status();
 if([operation isEqualToString:@"requestPermissions"]){BOOL allowed=AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)@{(__bridge NSString*)kAXTrustedCheckOptionPrompt:@YES});NSMutableDictionary *value=[status() mutableCopy];value[@"message"]=allowed?@"Pointer control is allowed.":@"Allow Orbit Display in System Settings → Privacy & Security → Accessibility, then check displays again.";return value;}
 if([operation isEqualToString:@"wiggle"])return wiggle(request);
 if([operation isEqualToString:@"createVirtual"])return createVirtual(request);
 if([operation isEqualToString:@"removeVirtual"]){NSNumber *displayId=request[@"displayId"];if(![displayId isKindOfClass:NSNumber.class]||!owned[displayId])return failure(@"Only virtual displays created by this Orbit helper may be removed.");if(restoreRecords)restoreNow();[owned removeObjectForKey:displayId];for(int attempt=0;attempt<30&&CGDisplayIsOnline(displayId.unsignedIntValue)==1;attempt++)usleep(100000);if(CGDisplayIsOnline(displayId.unsignedIntValue)==1){dispatch_async(dispatch_get_main_queue(),^{cleanup();});return @{@"ok":@NO,@"error":@"macOS requires the display helper to close before this virtual display can be removed.",@"restartRequired":@YES,@"displayId":displayId};}return @{@"ok":@YES,@"removed":displayId};}
 if([operation isEqualToString:@"restorePhysical"]){NSArray *records=restoreRecords?:@[];restoreNow();BOOL restored=NO;for(int attempt=0;attempt<30;attempt++){restored=YES;for(NSDictionary *record in records){CGDirectDisplayID d=resolveRestore(record);if(!d||CGDisplayIsActive(d)!=1)restored=NO;}if(restored)break;usleep(50000);}NSMutableDictionary *result=[status() mutableCopy];result[@"restored"]=@(restored);result[@"restoring"]=@(!restored);return result;}
 if([operation isEqualToString:@"mainDisplayOff"])return mainDisplayOff(request);
 if([operation isEqualToString:@"virtualOnly"])return failure(@"Physical display switching is not enabled until its restoration watchdog has been verified on this Mac.");
 if([operation isEqualToString:@"quit"]){dispatch_async(dispatch_get_main_queue(),^{cleanup();});return @{@"ok":@YES};}
 return failure(@"Unknown operation.");
}
int main(int argc,const char *argv[]){if(argc==2&&!strcmp(argv[1],"--restore-watchdog"))return watchdogMain();if(argc==3&&!strcmp(argv[1],"--display-mode")){@autoreleasepool{CGDisplayModeRef mode=CGDisplayCopyDisplayMode((CGDirectDisplayID)strtoul(argv[2],NULL,10));emit(modeInfo(mode));if(mode)CGDisplayModeRelease(mode);return 0;}}@autoreleasepool{
 [NSApplication sharedApplication];[NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];owned=[NSMutableDictionary dictionary];buffer=[NSMutableData data];input=[NSFileHandle fileHandleWithStandardInput];
 signal(SIGTERM,SIG_IGN);signal(SIGINT,SIG_IGN);
 sigtermSource=dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL,SIGTERM,0,dispatch_get_main_queue());dispatch_source_set_event_handler(sigtermSource,^{cleanup();});dispatch_resume(sigtermSource);
 sigintSource=dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL,SIGINT,0,dispatch_get_main_queue());dispatch_source_set_event_handler(sigintSource,^{cleanup();});dispatch_resume(sigintSource);
 input.readabilityHandler=^(NSFileHandle *file){NSData *data=file.availableData;dispatch_async(dispatch_get_main_queue(),^{
  if(!data.length){cleanup();return;}[buffer appendData:data];if(buffer.length>65536){emit(failure(@"Request exceeds 64 KiB."));cleanup();return;}
  while(YES){const unsigned char *bytes=buffer.bytes;NSUInteger end=0;while(end<buffer.length&&bytes[end]!='\n')end++;if(end==buffer.length)break;NSData *line=[buffer subdataWithRange:NSMakeRange(0,end)];[buffer replaceBytesInRange:NSMakeRange(0,end+1) withBytes:NULL length:0];if(!line.length)continue;
   @autoreleasepool { id request=[NSJSONSerialization JSONObjectWithData:line options:0 error:nil];NSDictionary *result;
   @try{result=[request isKindOfClass:NSDictionary.class]?handle(request):failure(@"Expected a JSON object.");}@catch(NSException *exception){result=failure(@"macOS rejected this display operation.");}
   NSMutableDictionary *reply=[result mutableCopy];id requestId=[request isKindOfClass:NSDictionary.class]?request[@"id"]:nil;if([requestId isKindOfClass:NSString.class]||[requestId isKindOfClass:NSNumber.class])reply[@"id"]=requestId;emit(reply); }
  }
 });};
 [[NSRunLoop mainRunLoop] run];return 0;
}}
