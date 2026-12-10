package com.example.good;
public class App extends android.app.Application { public static boolean created; @Override public void onCreate(){ super.onCreate(); created=true; android.util.Log.i("GoodApp","Application.onCreate"); } }
