package com.example.good;
public class MyService extends android.app.Service { public android.os.IBinder onBind(android.content.Intent i){return null;} public int onStartCommand(android.content.Intent i,int f,int s){ android.util.Log.i("GoodApp","service started"); return START_STICKY; } }
