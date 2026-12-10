package com.example.sim;
public class CallReceiver extends android.content.BroadcastReceiver { public void onReceive(android.content.Context c, android.content.Intent i){ android.util.Log.i("Sim","phone state="+i.getStringExtra("state")+" number="+i.getStringExtra("incoming_number")); } }
