package com.example.r8;

import android.database.Cursor;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsProvider;

/** declared android:enabled="false" (the app turns it on itself, as Shelter does); DocumentsProvider insists on its manifest flags. */
public class DocsProvider extends DocumentsProvider {
    @Override public boolean onCreate() { return true; }
    @Override public Cursor queryRoots(String[] p) { return null; }
    @Override public Cursor queryDocument(String id, String[] p) { return null; }
    @Override public Cursor queryChildDocuments(String id, String[] p, String o) { return null; }
    @Override public ParcelFileDescriptor openDocument(String id, String mode, CancellationSignal s) { return null; }
}
