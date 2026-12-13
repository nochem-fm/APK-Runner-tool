package com.example.screens;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.widget.EditText;

/** Saves by finish() (its onPause must run), deletes after a confirmation dialog. */
public class DetailActivity extends Activity {
    private EditText name;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setContentView(R.layout.detail);
        name = (EditText) findViewById(R.id.name);
        name.setText(getIntent().getStringExtra("item"));
        findViewById(R.id.save).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                setResult(RESULT_OK, new Intent().putExtra("item", name.getText().toString()));
                finish();
            }
        });
        findViewById(R.id.delete).setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                new AlertDialog.Builder(DetailActivity.this).setMessage(R.string.ask)
                    .setPositiveButton(R.string.delete, new DialogInterface.OnClickListener() {
                        @Override public void onClick(DialogInterface d, int w) {
                            setResult(RESULT_OK, new Intent().putExtra("item", "deleted"));
                            finish();
                        }
                    })
                    .setNegativeButton(R.string.cancel, null).show();
            }
        });
    }

    @Override protected void onPause() {
        super.onPause();
        Log.i("screens", "detail paused: " + name.getText());
    }
}
