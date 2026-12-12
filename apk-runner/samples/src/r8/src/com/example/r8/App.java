package com.example.r8;

import android.app.Application;
import org.lsposed.hiddenapibypass.HiddenApiBypass;

public class App extends Application {
    @Override public void onCreate() {
        super.onCreate();
        if (!HiddenApiBypass.addHiddenApiExemptions("")) throw new IllegalStateException("bypass refused");
        if (!new Pool().hello().equals("pool")) throw new IllegalStateException("pool");
    }
}
