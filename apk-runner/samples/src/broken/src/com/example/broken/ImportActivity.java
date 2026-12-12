package com.example.broken;

/** Not a bug: an import/share screen that does its work in onCreate and closes before it is shown. The harness used to go
 *  on to onStart after onDestroy and report a framework NPE (FragmentHostCallback mHost null); it must PASS. */
public class ImportActivity extends android.app.Activity {
    protected void onCreate(android.os.Bundle b) {
        super.onCreate(b);
        getFragmentManager();   // framework fragments, as the apps that showed the NPE used
        android.util.Log.i("Broken", "import done");
        setResult(RESULT_OK);
        finish();
    }
}
