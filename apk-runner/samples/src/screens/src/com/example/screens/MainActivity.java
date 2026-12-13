package com.example.screens;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.ListView;
import android.widget.TextView;

/** A list whose rows reach an OnItemClickListener (not a click handler of the row), opening a screen for a result. */
public class MainActivity extends Activity {
    static final String[] ITEMS = {"apples", "bread", "milk"};

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setContentView(R.layout.main);
        ListView list = (ListView) findViewById(R.id.list);
        list.setAdapter(new ArrayAdapter<String>(this, android.R.layout.simple_list_item_1, ITEMS));
        list.setOnItemClickListener(new AdapterView.OnItemClickListener() {
            @Override public void onItemClick(AdapterView<?> p, View v, int pos, long id) {
                startActivityForResult(new Intent(MainActivity.this, DetailActivity.class).putExtra("item", ITEMS[pos]), 7);
            }
        });
    }

    @Override protected void onResume() {
        super.onResume();
        Log.i("screens", "main resumed");
    }

    @Override protected void onActivityResult(int req, int code, Intent data) {
        super.onActivityResult(req, code, data);
        if (req == 7 && code == RESULT_OK && data != null)
            ((TextView) findViewById(R.id.status)).setText("saved: " + data.getStringExtra("item"));
    }
}
