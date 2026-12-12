package com.example.r8;

import android.app.Application;
import org.lsposed.hiddenapibypass.HiddenApiBypass;

public class App extends Application {
    private static int hidden(int x) { return x + 1; }   // stands for a hidden Android method
    @Override public void onCreate() {
        super.onCreate();
        if (!HiddenApiBypass.addHiddenApiExemptions("")) throw new IllegalStateException("bypass refused");
        if (!new Pool().hello().equals("pool")) throw new IllegalStateException("pool");
        try {
            if (!Integer.valueOf(42).equals(HiddenApiBypass.invoke(App.class, null, "hidden", 41))) throw new IllegalStateException("invoke");
            if (!"ABC".equals(HiddenApiBypass.invoke(String.class, "abc", "toUpperCase"))) throw new IllegalStateException("invoke narrowed");
            if (!(HiddenApiBypass.newInstance(Pool.class) instanceof Pool)) throw new IllegalStateException("newInstance");
        } catch (Exception e) { throw new IllegalStateException(e); }
    }
}
