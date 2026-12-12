package com.example.gestures;
import android.app.Activity; import android.content.Intent; import android.os.Bundle; import android.util.Log;
import android.view.*; import android.widget.*;
/** Test app for apkrun's gesture exploration: long press, drag, scroll (ScrollView), a fling-only area and a colors-only change. */
public class MainActivity extends Activity {
  TextView status; boolean armed; float y0;
  void set(String s){ status.setText(s); Log.i("Gestures", s); }
  @Override protected void onCreate(Bundle b){ super.onCreate(b);
    LinearLayout root=new LinearLayout(this); root.setOrientation(LinearLayout.VERTICAL);
    status=new TextView(this); status.setText("ready"); root.addView(status, new LinearLayout.LayoutParams(-1, 80));
    Button hold=new Button(this); hold.setText("Hold me");
    hold.setOnLongClickListener(new View.OnLongClickListener(){ public boolean onLongClick(View v){ set("long pressed"); return true; }});
    root.addView(hold, new LinearLayout.LayoutParams(-1, 120));
    // changes only colors, no text: apkrun must report "the picture changed", not "no visible effect"
    final LinearLayout page=root; Button dark=new Button(this); dark.setText("Blue");
    dark.setOnClickListener(new View.OnClickListener(){ public void onClick(View v){ page.setBackgroundColor(0xff1e5bd6); Log.i("Gestures", "blue"); }});
    root.addView(dark, new LinearLayout.LayoutParams(-1, 120));
    TextView drag=new TextView(this); drag.setText("Drag me");
    drag.setOnLongClickListener(new View.OnLongClickListener(){ public boolean onLongClick(View v){ armed=true; return true; }});
    drag.setOnTouchListener(new View.OnTouchListener(){ public boolean onTouch(View v, MotionEvent e){
      if(e.getActionMasked()==MotionEvent.ACTION_DOWN) y0=e.getRawY();
      if(e.getActionMasked()==MotionEvent.ACTION_MOVE && armed && Math.abs(e.getRawY()-y0)>100) set("dragged");
      if(e.getActionMasked()==MotionEvent.ACTION_UP) armed=false;
      return false; }});
    root.addView(drag, new LinearLayout.LayoutParams(-1, 120));
    // fling-only area: no click listener, only a horizontal swipe does something
    final GestureDetector gd=new GestureDetector(this, new GestureDetector.SimpleOnGestureListener(){
      @Override public boolean onDown(MotionEvent e){ return true; }
      @Override public boolean onFling(MotionEvent a, MotionEvent c, float vx, float vy){
        if(Math.abs(vx)>Math.abs(vy)){ set("swiped"); startActivity(new Intent(MainActivity.this, SwipedActivity.class)); return true; } return false; }});
    TextView area=new TextView(this); area.setText("Swipe area");
    area.setOnTouchListener(new View.OnTouchListener(){ public boolean onTouch(View v, MotionEvent e){ return gd.onTouchEvent(e); }});
    root.addView(area, new LinearLayout.LayoutParams(-1, 380));   // 500 before the Blue button: the page keeps its height
    ScrollView sv=new ScrollView(this); LinearLayout list=new LinearLayout(this); list.setOrientation(LinearLayout.VERTICAL);
    for(int i=0;i<40;i++){ TextView r=new TextView(this); r.setText("row "+i); list.addView(r, new LinearLayout.LayoutParams(-1, 60)); }
    sv.addView(list);
    sv.setOnScrollChangeListener(new View.OnScrollChangeListener(){ public void onScrollChange(View v,int x,int y,int ox,int oy){ if(y>0) set("scrolled"); }});
    root.addView(sv, new LinearLayout.LayoutParams(-1, 400));
    setContentView(root);
  } }
