// SPDX-License-Identifier: GPL-3.0-only
package com.limelight.personal;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/** Exposes one locally verified file to a user-chosen Android viewer using a scoped read grant. */
public final class PersonalFilesProvider extends ContentProvider {
  static Uri stage(Context context, File verified, String name) throws IOException {
    if (!OwnerConnection.safeName(name) || !canView(name))
      throw new IOException("Unsupported file name.");
    File dir = new File(context.getCacheDir(), "orbit-open");
    if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Storage unavailable.");
    File[] old = dir.listFiles();
    if (old != null)
      for (File f : old) if (f.lastModified() < System.currentTimeMillis() - 86400000L) f.delete();
    String id = UUID.randomUUID().toString();
    File dest = new File(dir, id);
    if (!verified.renameTo(dest)) throw new IOException("Cannot open downloaded file.");
    return new Uri.Builder()
        .scheme("content")
        .authority(context.getPackageName() + ".personal-files")
        .appendPath(id)
        .appendPath(name)
        .build();
  }

  public boolean onCreate() {
    return true;
  }

  private File file(Uri uri) {
    List<String> p = uri.getPathSegments();
    if (p.size() != 2
        || !p.get(0).matches("[0-9a-f-]{36}")
        || !OwnerConnection.safeName(p.get(1))
        || !canView(p.get(1))) throw new IllegalArgumentException();
    return new File(new File(getContext().getCacheDir(), "orbit-open"), p.get(0));
  }

  // Scheme-specific viewers for active documents, packages and playlists may run code
  // or contact other hosts. Those types remain available through Save as only.
  static boolean canView(String name) {
    int dot = name.lastIndexOf('.');
    if (dot < 1
        || !name.substring(dot + 1)
            .toLowerCase(Locale.ROOT)
            .matches(
                "txt|log|pdf|jpg|jpeg|png|gif|webp|bmp|heic|heif|avif|mp3|m4a|aac|ogg|oga|flac|wav|opus|mp4|m4v|webm|mov|mkv"))
      return false;
    switch (mime(name)) {
      case "text/plain":
      case "application/pdf":
      case "image/jpeg":
      case "image/png":
      case "image/gif":
      case "image/webp":
      case "image/bmp":
      case "image/heic":
      case "image/heif":
      case "image/avif":
      case "audio/mpeg":
      case "audio/mp4":
      case "audio/aac":
      case "audio/ogg":
      case "audio/flac":
      case "audio/wav":
      case "audio/x-wav":
      case "audio/opus":
      case "video/mp4":
      case "video/webm":
      case "video/quicktime":
      case "video/x-matroska":
        return true;
      default:
        return false;
    }
  }

  static String mime(String name) {
    int dot = name.lastIndexOf('.');
    String type =
        dot < 0
            ? null
            : MimeTypeMap.getSingleton()
                .getMimeTypeFromExtension(name.substring(dot + 1).toLowerCase(Locale.ROOT));
    return type == null ? "application/octet-stream" : type;
  }

  public String getType(Uri uri) {
    file(uri);
    return mime(uri.getLastPathSegment());
  }

  public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
    if (!"r".equals(mode)) throw new FileNotFoundException();
    return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
  }

  public Cursor query(Uri uri, String[] columns, String sel, String[] args, String order) {
    File file = file(uri);
    if (columns == null)
      columns = new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
    MatrixCursor result = new MatrixCursor(columns);
    if (file.isFile()) {
      MatrixCursor.RowBuilder row = result.newRow();
      for (String col : columns)
        row.add(
            OpenableColumns.DISPLAY_NAME.equals(col)
                ? uri.getLastPathSegment()
                : OpenableColumns.SIZE.equals(col) ? file.length() : null);
    }
    return result;
  }

  public int delete(Uri uri, String s, String[] a) {
    throw new UnsupportedOperationException();
  }

  public int update(Uri uri, ContentValues v, String s, String[] a) {
    throw new UnsupportedOperationException();
  }

  public Uri insert(Uri uri, ContentValues v) {
    throw new UnsupportedOperationException();
  }
}
