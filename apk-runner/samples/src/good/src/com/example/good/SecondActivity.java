package com.example.good;
public class SecondActivity extends android.app.Activity { @Override protected void onCreate(android.os.Bundle b){ super.onCreate(b); android.widget.TextView t=new android.widget.TextView(this); t.setText("2nd:"+getIntent().getStringExtra("name")); setContentView(t);} }
