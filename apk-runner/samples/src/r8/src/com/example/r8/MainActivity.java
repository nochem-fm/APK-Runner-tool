package com.example.r8;

import android.app.Activity;
import android.os.Bundle;
import android.widget.TextView;
import com.google.common.base.Joiner;

/** Opens only if the tool copes with two things R8 does: a removed trivial constructor (Single) and a class merged into a library class (Joiner). */
public class MainActivity extends Activity {
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        TextView t = new TextView(this);
        t.setText(Single.INSTANCE.hello() + " / " + new Joiner(" merged ", (byte) 0).mergedHello());
        setContentView(t);
    }
}
