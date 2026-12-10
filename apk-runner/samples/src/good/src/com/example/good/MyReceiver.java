package com.example.good;
public class MyReceiver extends android.content.BroadcastReceiver { public void onReceive(android.content.Context c, android.content.Intent i){ android.util.Log.i("GoodApp","received "+i.getAction()); } }
