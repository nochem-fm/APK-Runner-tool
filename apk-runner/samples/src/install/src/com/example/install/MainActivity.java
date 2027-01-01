package com.example.install;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.util.Log;
import android.util.Xml;
import android.widget.TextView;
import java.io.ByteArrayInputStream;
import java.io.StringReader;
import org.xml.sax.Attributes;
import org.xml.sax.SAXException;
import org.xml.sax.helpers.DefaultHandler;

/** Logs what Android grants at install time, and reads XML with android.util.Xml's SAX parser (native expat on a phone). */
public class MainActivity extends Activity {
    static final String DOC = "<?xml version=\"1.0\" encoding=\"UTF-8\"?><c:list xmlns:c=\"urn:c\"><c:rate currency=\"ILS\" rate=\"3.7\">\u05e9\u05e7\u05dc &amp; co</c:rate></c:list>";

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        TextView t = new TextView(this);
        t.setText("ready");
        setContentView(t);
        for (String p : new String[]{"android.permission.INTERNET", "android.permission.CAMERA", getPackageName() + ".OWN",
                                     getPackageName() + ".NOT_ASKED", getPackageName() + ".ASK_ME"})
            Log.i("Install", p + "=" + (checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED));
        try {
            final StringBuilder s = new StringBuilder();
            DefaultHandler h = new DefaultHandler() {
                @Override public void startElement(String uri, String local, String q, Attributes a) {
                    s.append('<').append(uri).append('|').append(local).append('|').append(q);
                    if (a.getLength() > 0) s.append(' ').append(a.getValue("currency")).append('=').append(a.getValue("", "rate"));
                }
                @Override public void characters(char[] c, int from, int n) { s.append(c, from, n); }
                @Override public void endDocument() { s.append(" end"); }
            };
            Xml.parse(new ByteArrayInputStream(DOC.getBytes("UTF-8")), Xml.Encoding.UTF_8, h);
            Log.i("Install", "stream: " + s); s.setLength(0);
            Xml.parse(new StringReader(DOC), h);
            Log.i("Install", "reader: " + s); s.setLength(0);
            Xml.parse("<!DOCTYPE a SYSTEM \"http://example.invalid/a.dtd\"><a/>", h);
            Log.i("Install", "dtd: " + s);
        } catch (Exception e) { throw new RuntimeException(e); }
        try { Xml.parse("<a><b></a>", new DefaultHandler()); Log.i("Install", "broken xml accepted"); }
        catch (SAXException e) { Log.i("Install", "broken xml refused"); }
    }
}
