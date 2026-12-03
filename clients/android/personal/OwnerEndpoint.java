// SPDX-License-Identifier: GPL-3.0-only
package com.limelight.personal;

import android.content.Context;
import android.os.Build;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.List;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONArray;
import org.json.JSONObject;

final class OwnerEndpoint {
  final String host, id, fingerprint, token;
  final int port;
  String name;

  private OwnerEndpoint(URI uri) throws IOException {
    String path = uri.getRawPath(), fragment = uri.getRawFragment();
    if (!"orbit-personal".equals(uri.getScheme())
        || uri.getHost() == null
        || uri.getRawUserInfo() != null
        || uri.getRawQuery() != null
        || uri.getPort() < 1
        || uri.getPort() > 65535
        || path == null
        || !path.matches("/[0-9a-f]{32}")
        || fragment == null
        || !fragment.matches("[0-9a-f]{64}:[A-Za-z0-9_-]{43}")) {
      throw new IOException("Invalid device setup code.");
    }
    host = uri.getHost().replaceAll("^\\[|\\]$", "");
    port = uri.getPort();
    id = path.substring(1);
    fingerprint = fragment.substring(0, 64);
    token = fragment.substring(65);
    name = host;
  }

  static OwnerEndpoint parse(String value) throws IOException {
    try {
      return new OwnerEndpoint(new URI(value.trim()));
    } catch (java.net.URISyntaxException e) {
      throw new IOException("Invalid device setup code.");
    }
  }

  String setup() {
    return "orbit-personal://"
        + (host.contains(":") ? "[" + host + "]" : host)
        + ":"
        + port
        + "/"
        + id
        + "#"
        + fingerprint
        + ":"
        + token;
  }

  // API 21/22 lack Android Keystore AES-GCM. Keep enrollments in process memory there.
  private static final List<OwnerEndpoint> memory = new ArrayList<>();

  private static SecretKey key() throws Exception {
    KeyStore store = KeyStore.getInstance("AndroidKeyStore");
    store.load(null);
    String alias = "orbit.personal.devices.v1";
    if (store.containsAlias(alias)) return (SecretKey) store.getKey(alias, null);
    KeyGenerator generator =
        KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
    generator.init(
        new KeyGenParameterSpec.Builder(
                alias, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build());
    return generator.generateKey();
  }

  static List<OwnerEndpoint> load(Context context) throws Exception {
    if (Build.VERSION.SDK_INT < 23) return new ArrayList<>(memory);
    List<OwnerEndpoint> result = new ArrayList<>();
    AtomicFile file = new AtomicFile(new File(context.getNoBackupFilesDir(), "personal-devices"));
    byte[] payload;
    try {
      payload = file.readFully();
    } catch (java.io.FileNotFoundException e) {
      return result;
    }
    if (payload.length < 28 || payload.length > 65536)
      throw new IOException("Invalid stored devices.");
    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
    cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, payload, 0, 12));
    JSONArray devices =
        new JSONArray(
            new String(cipher.doFinal(payload, 12, payload.length - 12), StandardCharsets.UTF_8));
    for (int i = 0; i < devices.length(); i++) {
      JSONObject item = devices.getJSONObject(i);
      OwnerEndpoint endpoint = parse(item.getString("setup"));
      endpoint.name = item.getString("name");
      result.add(endpoint);
    }
    return result;
  }

  static void save(Context context, List<OwnerEndpoint> devices) throws Exception {
    if (Build.VERSION.SDK_INT < 23) {
      memory.clear();
      memory.addAll(devices);
      return;
    }
    JSONArray data = new JSONArray();
    for (OwnerEndpoint device : devices)
      data.put(new JSONObject().put("setup", device.setup()).put("name", device.name));
    Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
    cipher.init(Cipher.ENCRYPT_MODE, key());
    byte[] encrypted = cipher.doFinal(data.toString().getBytes(StandardCharsets.UTF_8));
    AtomicFile file = new AtomicFile(new File(context.getNoBackupFilesDir(), "personal-devices"));
    FileOutputStream out = file.startWrite();
    try {
      out.write(cipher.getIV());
      out.write(encrypted);
      file.finishWrite(out);
    } catch (IOException e) {
      file.failWrite(out);
      throw e;
    }
  }
}
