package com.example.good;
import android.app.Activity; import android.os.Bundle; import android.view.View; import android.widget.*; import android.content.Intent; import android.util.Log;
public class MainActivity extends Activity {
  @Override protected void onCreate(Bundle b){ super.onCreate(b); setContentView(R.layout.main);
    final EditText in=(EditText)findViewById(R.id.input); final TextView t=(TextView)findViewById(R.id.title);
    findViewById(R.id.go).setOnClickListener(new View.OnClickListener(){ public void onClick(View v){
      String s=in.getText().toString(); Log.i("GoodApp","clicked with "+s); t.setText("Hi "+s);
      Intent i=new Intent(MainActivity.this, SecondActivity.class); i.putExtra("name", s); startActivity(i);
      Toast.makeText(MainActivity.this,"started",Toast.LENGTH_SHORT).show(); }});
  } }
