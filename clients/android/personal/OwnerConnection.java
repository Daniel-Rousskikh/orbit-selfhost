// SPDX-License-Identifier: GPL-3.0-only
package com.limelight.personal;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.Proxy;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.concurrent.TimeUnit;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import okhttp3.Call;
import okhttp3.HttpUrl;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import org.json.JSONObject;

final class OwnerConnection {
  interface Progress {
    void update(String activity, long done, long total);
  }

  static final class Failure extends IOException {
    Failure(String message) {
      super(message);
    }
  }

  private final OkHttpClient client;
  private final OwnerEndpoint device;
  private volatile boolean cancelled;
  private volatile Call active;

  OwnerConnection(OwnerEndpoint device) throws Exception {
    this.device = device;
    X509TrustManager trust =
        new X509TrustManager() {
          public X509Certificate[] getAcceptedIssuers() {
            return new X509Certificate[0];
          }

          public void checkClientTrusted(X509Certificate[] chain, String type)
              throws CertificateException {
            throw new CertificateException();
          }

          public void checkServerTrusted(X509Certificate[] chain, String type)
              throws CertificateException {
            try {
              if (chain == null || chain.length == 0) throw new CertificateException();
              chain[0].checkValidity();
              if (!device.fingerprint.equals(hex(digest().digest(chain[0].getEncoded()))))
                throw new CertificateException();
            } catch (Exception e) {
              throw new CertificateException("Personal endpoint certificate mismatch.");
            }
          }
        };
    SSLContext tls = SSLContext.getInstance("TLS");
    tls.init(null, new TrustManager[] {trust}, null);
    client =
        new OkHttpClient.Builder()
            .sslSocketFactory(tls.getSocketFactory(), trust)
            .hostnameVerifier((hostname, session) -> hostname.equalsIgnoreCase(device.host))
            .proxy(Proxy.NO_PROXY)
            .followRedirects(false)
            .followSslRedirects(false)
            .retryOnConnectionFailure(false)
            .connectTimeout(7, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .build();
  }

  static String hex(byte[] data) {
    char[] chars = new char[data.length * 2], digits = "0123456789abcdef".toCharArray();
    for (int i = 0; i < data.length; i++) {
      chars[2 * i] = digits[(data[i] & 255) >>> 4];
      chars[2 * i + 1] = digits[data[i] & 15];
    }
    return new String(chars);
  }

  static MessageDigest digest() {
    try {
      return MessageDigest.getInstance("SHA-256");
    } catch (Exception e) {
      throw new AssertionError(e);
    }
  }

  void cancel() {
    cancelled = true;
    Call call = active;
    if (call != null) call.cancel();
    client.connectionPool().evictAll();
  }

  void check() throws Failure {
    if (cancelled || Thread.currentThread().isInterrupted())
      throw new Failure("Operation stopped. Select the file to resume.");
  }

  private Request.Builder request(String route, String root, String path) {
    HttpUrl.Builder url =
        new HttpUrl.Builder()
            .scheme("https")
            .host(device.host)
            .port(device.port)
            .addPathSegment("v1")
            .addPathSegment(route);
    if (root != null) {
      url.addQueryParameter("root", root);
      url.addQueryParameter("path", path);
    }
    return new Request.Builder()
        .url(url.build())
        .header("Authorization", "Bearer " + device.token)
        .header("Accept-Encoding", "identity");
  }

  private Response execute(Request request) throws IOException {
    check();
    Call call = client.newCall(request);
    active = call;
    if (cancelled) call.cancel();
    return call.execute();
  }

  private static Failure status(int code, String route) {
    if (code == 401 || code == 403)
      return new Failure("Access denied. Check this device’s grants or re-enroll it.");
    if (code == 404)
      return new Failure(
          route.equals("clipboard")
              ? "This device’s text mailbox is empty."
              : "The selected item is unavailable.");
    if (code == 413) return new Failure("The listing or clipboard text is too large.");
    return new Failure("The endpoint returned HTTP " + code + ".");
  }

  private static byte[] bounded(InputStream in, int limit) throws IOException {
    ByteArrayOutputStream out = new ByteArrayOutputStream();
    byte[] block = new byte[16384];
    int n;
    while ((n = in.read(block)) != -1) {
      if (out.size() + n > limit) throw new Failure("Response exceeds the allowed size.");
      out.write(block, 0, n);
    }
    return out.toByteArray();
  }

  JSONObject json(String route, String root, String path, JSONObject put) throws Exception {
    Request.Builder request = request(route, root, path);
    if (put != null)
      request.put(
          RequestBody.create(put.toString(), MediaType.get("application/json; charset=utf-8")));
    try (Response response = execute(request.build())) {
      if (!response.isSuccessful()) throw status(response.code(), route);
      if (response.code() == 204 || response.body() == null) return new JSONObject();
      byte[] data =
          bounded(
              response.body().byteStream(), route.equals("files") ? 8 * 1024 * 1024 : 512 * 1024);
      return data.length == 0
          ? new JSONObject()
          : new JSONObject(new String(data, StandardCharsets.UTF_8));
    }
  }

  static boolean safeName(String name) {
    return !name.isEmpty()
        && !name.equals(".")
        && !name.equals("..")
        && name.length() <= 255
        && name.indexOf('/') < 0
        && name.indexOf('\\') < 0
        && !name.matches(".*[\\p{Cc}\\p{Cf}].*")
        && name.indexOf('\n') < 0;
  }

  private static void remove(File f) throws IOException {
    if (f.exists() && !f.delete()) throw new IOException("Cannot clear partial transfer.");
  }

  private void verify(File part, File tag, String sha, long total, Progress progress)
      throws IOException {
    progress.update("Verifying", 0, total);
    byte[] buffer = new byte[65536];
    long last = 0;
    MessageDigest hash = digest();
    long verified = 0;
    try (InputStream in = new FileInputStream(part)) {
      int n;
      while ((n = in.read(buffer)) != -1) {
        check();
        hash.update(buffer, 0, n);
        verified += n;
        long now = android.os.SystemClock.elapsedRealtime();
        if (now - last > 180) {
          progress.update("Verifying", verified, total);
          last = now;
        }
      }
    }
    if (!hex(hash.digest()).equals(sha)) {
      remove(part);
      remove(tag);
      throw new Failure("SHA-256 verification failed. Download discarded.");
    }
  }

  File download(File cache, String root, String path, long listedSize, Progress progress)
      throws Exception {
    String key =
        hex(
            digest()
                .digest(
                    (device.fingerprint + "/" + device.id + "/" + root + "/" + path)
                        .getBytes(StandardCharsets.UTF_8)));
    File dir = new File(cache, "orbit-partials");
    if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Storage unavailable.");
    File part = new File(dir, key + ".part"), tag = new File(dir, key + ".sha");
    String saved = "";
    if (tag.isFile())
      try (InputStream in = new FileInputStream(tag)) {
        saved = new String(bounded(in, 65), StandardCharsets.US_ASCII);
      }
    if (!saved.matches("[0-9a-f]{64}")) {
      remove(part);
      remove(tag);
    }
    while (true) {
      check();
      long offset = part.length();
      Request.Builder builder = request("content", root, path);
      if (offset > 0)
        builder.header("Range", "bytes=" + offset + "-").header("If-Match", "\"" + saved + "\"");
      try (Response response = execute(builder.build())) {
        int code = response.code();
        if (code == 202) {
          long done = 0, total = listedSize;
          if (response.body() != null) {
            JSONObject prep =
                new JSONObject(
                    new String(
                        bounded(response.body().byteStream(), 8192), StandardCharsets.UTF_8));
            done = prep.optLong("processed", 0);
            total = prep.optLong("size", listedSize);
          }
          progress.update("Preparing on host", done, total);
          Thread.sleep(1000);
          continue;
        }
        if (code == 416
            && offset > 0
            && ("bytes */" + offset).equals(response.header("Content-Range"))) {
          // A previous full, verified transfer may have been kept when its picker was cancelled.
          try (Response head = execute(request("content", root, path).head().build())) {
            if (head.code() == 200
                && saved.equals(head.header("X-Orbit-SHA256"))
                && ("\"" + saved + "\"").equals(head.header("ETag"))
                && Long.toString(offset).equals(head.header("Content-Length"))) {
              verify(part, tag, saved, offset, progress);
              return part;
            }
            if (head.code() == 401 || head.code() == 403) throw status(head.code(), "content");
          }
        }
        if (code == 412 || code == 416) {
          remove(part);
          remove(tag);
          if (offset == 0) throw status(code, "content");
          saved = "";
          continue;
        }
        if (code != 200 && code != 206) throw status(code, "content");
        String sha = response.header("X-Orbit-SHA256", "");
        if (!sha.matches("[0-9a-f]{64}")
            || !("\"" + sha + "\"").equals(response.header("ETag"))
            || response.body() == null)
          throw new Failure("File verification information is missing.");
        long length = response.body().contentLength();
        if (length < 0) throw new Failure("File size is missing.");
        if (code == 200) {
          offset = 0;
          remove(part);
        }
        if (length > dir.getUsableSpace())
          throw new Failure("Not enough private storage to download this file.");
        long total = length + offset;
        if (total < length
            || (code == 206
                && (offset == 0
                    || !sha.equals(saved)
                    || !("bytes " + offset + "-" + (total - 1) + "/" + total)
                        .equals(response.header("Content-Range")))))
          throw new Failure("File resume information did not match.");
        try (FileOutputStream out = new FileOutputStream(tag)) {
          out.write(sha.getBytes(StandardCharsets.US_ASCII));
        }
        byte[] buffer = new byte[65536];
        long received = offset, last = 0;
        try (FileOutputStream out = new FileOutputStream(part, offset > 0);
            InputStream in = response.body().byteStream()) {
          int n;
          while ((n = in.read(buffer)) != -1) {
            check();
            if (n > total - received) {
              remove(part);
              throw new Failure("File exceeded the declared length.");
            }
            out.write(buffer, 0, n);
            received += n;
            long now = android.os.SystemClock.elapsedRealtime();
            if (now - last > 180) {
              progress.update("Downloading", received, total);
              last = now;
            }
          }
        }
        if (received != total)
          throw new Failure("Download interrupted. Select the file to resume.");
        verify(part, tag, sha, total, progress);
        return part;
      }
    }
  }
}
