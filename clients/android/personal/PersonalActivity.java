// SPDX-License-Identifier: GPL-3.0-only
package com.limelight.personal;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.text.format.Formatter;
import android.view.View;
import android.view.WindowManager;
import android.widget.*;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.net.ssl.SSLException;
import org.json.JSONArray;
import org.json.JSONObject;

public final class PersonalActivity extends Activity {
  private static final ExecutorService worker = Executors.newSingleThreadExecutor();
  private static final int SAVE = 901;
  private List<OwnerEndpoint> devices = new ArrayList<>();
  private OwnerEndpoint selected;
  private JSONObject info;
  private String root, rootName, path = "";
  private File pendingSave;
  private String pendingName;
  private OwnerConnection connection;
  private int generation;
  private boolean foreground, busy;
  private LinearLayout page, buttons, clipboardButtons;
  private TextView status, location;
  private ListView listing;
  private ProgressBar progress;
  private Button deviceButton, send, copy, up, refresh, stop;
  private final List<Row> rows = new ArrayList<>();
  private ArrayAdapter<Row> adapter;

  private static final class Row {
    final String id, name, type, detail;
    final long size;

    Row(String id, String name, String type, long size, String detail) {
      this.id = id;
      this.name = name;
      this.type = type;
      this.size = size;
      this.detail = detail;
    }

    public String toString() {
      return name + "\n" + detail;
    }
  }

  @Override
  public void onCreate(Bundle saved) {
    super.onCreate(saved);
    setTitle("Files & clipboard");
    page = new LinearLayout(this);
    page.setOrientation(LinearLayout.VERTICAL);
    page.setFitsSystemWindows(true);
    int padding = (int) (12 * getResources().getDisplayMetrics().density);
    page.setPadding(padding, padding, padding, padding);
    setContentView(page);
    TextView title = new TextView(this);
    title.setTextSize(24);
    title.setText("Files & clipboard");
    page.addView(title);
    buttons = line();
    deviceButton = button(buttons, "Choose device", v -> choose());
    button(buttons, "Enroll device", v -> enroll());
    clipboardButtons = line();
    send = button(clipboardButtons, "Send clipboard", v -> sendClipboard());
    copy = button(clipboardButtons, "Copy on this device", v -> copyClipboard());
    LinearLayout nav = line();
    up = button(nav, "Up", v -> up());
    refresh = button(nav, "Refresh", v -> refresh());
    stop =
        button(
            nav,
            "Stop",
            v -> {
              cancel();
              message("Stopped. Select the file again to resume.");
            });
    location = new TextView(this);
    location.setTextSize(18);
    page.addView(location);
    status = new TextView(this);
    status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
    page.addView(status);
    progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
    progress.setMax(1000);
    page.addView(progress);
    listing = new ListView(this);
    page.addView(listing, new LinearLayout.LayoutParams(-1, 0, 1));
    adapter = new ArrayAdapter<>(this, android.R.layout.simple_list_item_1, rows);
    listing.setAdapter(adapter);
    listing.setOnItemClickListener((parent, v, index, id) -> selectRow(rows.get(index)));
    try {
      devices = OwnerEndpoint.load(this);
    } catch (Exception e) {
      message("Saved device credentials could not be read.");
    }
    if (devices.size() == 1) {
      selected = devices.get(0);
      refresh();
    } else
      message(
          devices.isEmpty()
              ? "Enroll this Android device using a setup code from your personal host."
              : "Choose a personal host.");
    controls();
  }

  private LinearLayout line() {
    LinearLayout l = new LinearLayout(this);
    l.setOrientation(LinearLayout.HORIZONTAL);
    page.addView(l);
    return l;
  }

  private Button button(LinearLayout line, String text, View.OnClickListener listener) {
    Button b = new Button(this);
    b.setAllCaps(false);
    b.setText(text);
    b.setOnClickListener(listener);
    line.addView(b, new LinearLayout.LayoutParams(0, -2, 1));
    return b;
  }

  private void message(String text) {
    status.setText(text);
  }

  private boolean granted(String value) {
    if (info == null) return false;
    JSONArray g = info.optJSONArray("grants");
    if (g != null)
      for (int i = 0; i < g.length(); i++) if (value.equals(g.optString(i))) return true;
    return false;
  }

  private void controls() {
    deviceButton.setEnabled(!devices.isEmpty());
    deviceButton.setText(selected == null ? "Choose device" : selected.name + " ▾");
    send.setEnabled(!busy && granted("clipboard"));
    copy.setEnabled(!busy && granted("clipboard"));
    refresh.setEnabled(!busy && selected != null);
    stop.setVisibility(busy ? View.VISIBLE : View.GONE);
    progress.setVisibility(busy ? View.VISIBLE : View.GONE);
    up.setEnabled(!busy && root != null);
    listing.setEnabled(!busy);
    location.setText(
        root == null ? "Approved folders" : rootName + (path.isEmpty() ? "" : " / " + path));
  }

  private void cancel() {
    generation++;
    if (connection != null) connection.cancel();
    connection = null;
    busy = false;
    progress.setIndeterminate(false);
    controls();
  }

  @Override
  protected void onResume() {
    super.onResume();
    foreground = true;
  }

  @Override
  protected void onPause() {
    foreground = false;
    super.onPause();
  }

  @Override
  protected void onStop() {
    super.onStop();
    if (busy) {
      cancel();
      message("Stopped while Orbit was in the background. Refresh or select the file to resume.");
    }
  }

  @Override
  protected void onDestroy() {
    cancel();
    super.onDestroy();
  }

  private interface Job<T> {
    T run(OwnerConnection connection, int turn) throws Exception;
  }

  private interface Complete<T> {
    void accept(T result) throws Exception;
  }

  private <T> void work(OwnerEndpoint endpoint, String label, Job<T> job, Complete<T> complete) {
    cancel();
    int turn = generation;
    busy = true;
    message(label);
    progress.setIndeterminate(true);
    controls();
    try {
      connection = new OwnerConnection(endpoint);
    } catch (Exception e) {
      busy = false;
      controls();
      message("Could not configure encrypted transport.");
      return;
    }
    OwnerConnection own = connection;
    worker.execute(
        () -> {
          try {
            T result = job.run(own, turn);
            runOnUiThread(
                () -> {
                  if (turn != generation || isDestroyed()) return;
                  busy = false;
                  progress.setIndeterminate(false);
                  controls();
                  try {
                    complete.accept(result);
                  } catch (Exception e) {
                    message("Could not finish this operation on the device.");
                  }
                });
          } catch (Exception e) {
            runOnUiThread(
                () -> {
                  if (turn != generation || isDestroyed()) return;
                  busy = false;
                  controls();
                  if (e instanceof OwnerConnection.Failure) message(e.getMessage());
                  else if (e instanceof SSLException)
                    message(
                        "Certificate check failed. Verify the host and enroll again if its identity"
                            + " changed.");
                  else if (e instanceof java.net.ConnectException
                      || e instanceof java.net.UnknownHostException
                      || e instanceof java.net.NoRouteToHostException
                      || e instanceof java.net.SocketTimeoutException)
                    message(
                        "Device offline or unreachable. Check the endpoint and your LAN/VPN, then"
                            + " refresh.");
                  else if (e instanceof org.json.JSONException)
                    message("The host returned unexpected data.");
                  else
                    message(
                        "Operation failed. Check the device’s LAN/VPN connection and free storage,"
                            + " then retry.");
                });
          } finally {
            own.cancel();
          }
        });
  }

  private void choose() {
    String[] items = new String[devices.size()];
    for (int i = 0; i < items.length; i++)
      items[i] = devices.get(i).name + " · " + devices.get(i).host;
    AlertDialog.Builder b =
        new AlertDialog.Builder(this)
            .setTitle("Personal devices")
            .setItems(
                items,
                (dlg, n) -> {
                  selected = devices.get(n);
                  reset();
                  refresh();
                });
    if (selected != null)
      b.setNeutralButton(
          "Forget current",
          (dlg, n) ->
              new AlertDialog.Builder(this)
                  .setMessage(
                      "Forget this enrollment on Android? You can also revoke it on the host.")
                  .setPositiveButton(
                      "Forget",
                      (d, i) -> {
                        List<OwnerEndpoint> next = new ArrayList<>(devices);
                        next.remove(selected);
                        try {
                          OwnerEndpoint.save(this, next);
                          devices = next;
                          selected = null;
                          reset();
                          message("Device forgotten.");
                        } catch (Exception e) {
                          message("Could not update secure storage.");
                        }
                      })
                  .setNegativeButton("Cancel", null)
                  .show());
    b.show();
  }

  private void enroll() {
    EditText entry = new EditText(this);
    entry.setHint("Personal setup code");
    entry.setSingleLine();
    entry.setSaveEnabled(false);
    entry.setInputType(
        InputType.TYPE_CLASS_TEXT
            | InputType.TYPE_TEXT_VARIATION_PASSWORD
            | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
    if (android.os.Build.VERSION.SDK_INT >= 26)
      entry.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
    AlertDialog dlg =
        new AlertDialog.Builder(this)
            .setTitle("Enroll personal device")
            .setMessage("Paste the setup code issued for this Android device on your host.")
            .setView(entry)
            .setPositiveButton(
                "Connect",
                (dialog, i) -> {
                  try {
                    OwnerEndpoint newDevice = OwnerEndpoint.parse(entry.getText().toString());
                    entry.setText("");
                    work(
                        newDevice,
                        "Verifying the endpoint…",
                        (conn, turn) -> inspect(conn, newDevice),
                        result -> {
                          newDevice.name = result.getString("name");
                          List<OwnerEndpoint> next = new ArrayList<>(devices);
                          next.removeIf(
                              d ->
                                  d.id.equals(newDevice.id)
                                      && d.fingerprint.equals(newDevice.fingerprint));
                          if (next.size() >= 32) throw new IOException();
                          next.add(newDevice);
                          OwnerEndpoint.save(this, next);
                          devices = next;
                          selected = newDevice;
                          reset();
                          showInfo(result);
                        });
                  } catch (Exception e) {
                    message("Invalid personal device setup code.");
                  }
                })
            .setNegativeButton("Cancel", null)
            .create();
    if (dlg.getWindow() != null) dlg.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    dlg.show();
  }

  private JSONObject inspect(OwnerConnection conn, OwnerEndpoint endpoint) throws Exception {
    JSONObject result = conn.json("info", null, null, null);
    if (!endpoint.id.equals(result.getString("deviceId"))
        || result.getString("name").length() > 200)
      throw new OwnerConnection.Failure("The enrollment belongs to a different device.");
    return result;
  }

  private void reset() {
    cancel();
    info = null;
    root = null;
    path = "";
    rows.clear();
    adapter.notifyDataSetChanged();
    controls();
  }

  private void refresh() {
    if (selected == null) return;
    if (root != null) {
      directory(root, rootName, path);
      return;
    }
    OwnerEndpoint d = selected;
    work(d, "Connecting to " + d.name + "…", (conn, t) -> inspect(conn, d), this::showInfo);
  }

  private void showInfo(JSONObject result) throws Exception {
    info = result;
    root = null;
    path = "";
    rows.clear();
    JSONArray folders = result.getJSONArray("roots");
    if (granted("files"))
      for (int i = 0; i < folders.length(); i++) {
        JSONObject f = folders.getJSONObject(i);
        rows.add(new Row(f.getString("id"), f.getString("name"), "root", 0, "Approved folder"));
      }
    adapter.notifyDataSetChanged();
    controls();
    message(
        rows.isEmpty()
            ? "Connected. No file roots are granted."
            : "Connected · " + rows.size() + " approved folders");
  }

  private void directory(String id, String name, String target) {
    work(
        selected,
        "Listing folder…",
        (conn, t) -> conn.json("files", id, target, null),
        result -> {
          root = id;
          rootName = name;
          path = target;
          rows.clear();
          JSONArray entries = result.getJSONArray("entries");
          for (int i = 0; i < entries.length(); i++) {
            JSONObject e = entries.getJSONObject(i);
            String filename = e.getString("name"), type = e.getString("type");
            if (!OwnerConnection.safeName(filename)) continue;
            if ("directory".equals(type)) rows.add(new Row(null, filename, type, 0, "Folder"));
            if ("file".equals(type)) {
              long n = e.getLong("size");
              rows.add(
                  new Row(
                      null,
                      filename,
                      type,
                      n,
                      PersonalFilesProvider.mime(filename)
                          + " · "
                          + Formatter.formatFileSize(this, n)));
            }
          }
          adapter.notifyDataSetChanged();
          listing.setSelection(0);
          controls();
          message(rows.size() + " items");
        });
  }

  private void up() {
    if (path.isEmpty()) {
      root = null;
      refresh();
    } else {
      int cut = path.lastIndexOf('/');
      directory(root, rootName, cut < 0 ? "" : path.substring(0, cut));
    }
  }

  private void selectRow(Row row) {
    if (busy) return;
    if (row.type.equals("root")) {
      directory(row.id, row.name, "");
      return;
    }
    String p = path.isEmpty() ? row.name : path + "/" + row.name;
    if (row.type.equals("directory")) {
      directory(root, rootName, p);
      return;
    }
    AlertDialog.Builder actions =
        new AlertDialog.Builder(this)
            .setTitle(row.name)
            .setMessage(row.detail)
            .setNeutralButton("Save as…", (d, i) -> transfer(row, p, false))
            .setNegativeButton("Cancel", null);
    if (PersonalFilesProvider.canView(row.name))
      actions.setPositiveButton("Open", (d, i) -> transfer(row, p, true));
    actions.show();
  }

  private void transfer(Row row, String path, boolean open) {
    String id = root;
    work(
        selected,
        "Requesting file…",
        (conn, turn) ->
            conn.download(
                getCacheDir(),
                id,
                path,
                row.size,
                (phase, done, total) ->
                    runOnUiThread(
                        () -> {
                          if (turn != generation) return;
                          progress.setIndeterminate(total <= 0);
                          if (total > 0) progress.setProgress((int) (1000.0 * done / total));
                          message(
                              phase
                                  + " · "
                                  + Formatter.formatFileSize(this, done)
                                  + " / "
                                  + Formatter.formatFileSize(this, total));
                        })),
        file -> {
          if (open) {
            Uri uri = PersonalFilesProvider.stage(this, file, row.name);
            Intent intent =
                new Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, PersonalFilesProvider.mime(row.name))
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try {
              startActivity(intent);
            } catch (android.content.ActivityNotFoundException unavailable) {
              message("No viewer found. Select Save as… to export the file.");
              return;
            }
            message("File verified.");
          } else {
            pendingSave = file;
            pendingName = row.name;
            Intent pick =
                new Intent(Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(PersonalFilesProvider.mime(row.name))
                    .putExtra(Intent.EXTRA_TITLE, row.name);
            startActivityForResult(pick, SAVE);
            message("Choose where to save the verified file.");
          }
        });
  }

  @Override
  protected void onActivityResult(int request, int result, Intent data) {
    super.onActivityResult(request, result, data);
    if (request != SAVE || pendingSave == null) return;
    File source = pendingSave;
    pendingSave = null;
    if (result != RESULT_OK || data == null || data.getData() == null) {
      message("Save cancelled.");
      return;
    }
    Uri uri = data.getData();
    String name = pendingName;
    if (!"content".equals(uri.getScheme())) {
      message("Choose an Android document destination.");
      return;
    }
    work(
        selected,
        "Saving verified file…",
        (conn, turn) -> {
          try (FileInputStream in = new FileInputStream(source);
              OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
            if (out == null) throw new IOException();
            byte[] b = new byte[65536];
            int n;
            while ((n = in.read(b)) != -1) {
              conn.check();
              out.write(b, 0, n);
            }
            out.flush();
          }
          return true;
        },
        ok -> {
          source.delete();
          message("Saved " + name);
        });
  }

  private ClipboardManager clipboard() {
    return (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
  }

  private void sendClipboard() {
    if (!foreground || !hasWindowFocus()) return;
    ClipData data = clipboard().getPrimaryClip();
    if (data == null
        || data.getItemCount() == 0
        || !data.getDescription().hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN)
        || data.getItemAt(0).getText() == null) {
      message("The foreground clipboard has no plain text.");
      return;
    }
    String text = data.getItemAt(0).getText().toString();
    if (text.getBytes(StandardCharsets.UTF_8).length > 65536) {
      message("Clipboard text must be 64 KiB or smaller.");
      return;
    }
    work(
        selected,
        "Sending text…",
        (conn, t) -> conn.json("clipboard", null, null, new JSONObject().put("text", text)),
        reply -> message("Text sent to the personal mailbox."));
  }

  private void copyClipboard() {
    work(
        selected,
        "Getting text…",
        (conn, t) -> conn.json("clipboard", null, null, null).getString("text"),
        text -> {
          if (!foreground || !hasWindowFocus()) {
            message("Return to Orbit and tap Copy on this device again.");
            return;
          }
          if (text.getBytes(StandardCharsets.UTF_8).length > 65536) {
            message("Clipboard text exceeds the size limit.");
            return;
          }
          ClipData value = ClipData.newPlainText("Orbit", text);
          if (android.os.Build.VERSION.SDK_INT >= 33) {
            android.os.PersistableBundle extras = new android.os.PersistableBundle();
            extras.putBoolean("android.content.extra.IS_SENSITIVE", true);
            value.getDescription().setExtras(extras);
          }
          clipboard().setPrimaryClip(value);
          message("Copied on this device.");
        });
  }
}
