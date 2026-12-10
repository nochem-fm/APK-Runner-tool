package com.example.gestures;
public class SwipedActivity extends android.app.Activity { @Override protected void onCreate(android.os.Bundle b){ super.onCreate(b); android.widget.TextView t=new android.widget.TextView(this); t.setText("swiped screen"); setContentView(t);} }
