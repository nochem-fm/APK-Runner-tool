package com.example.r8;

import com.google.common.base.Splitter;
import java.util.Collections;
import java.util.Iterator;

/** like okhttp3.ConnectionPool in wa_logger: an app class that R8 made implement guava's (private) Splitter.Strategy */
public class Pool implements Splitter.Strategy {
    @Override public Iterator<String> iterator(Splitter s, CharSequence c) { return Collections.<String>emptyList().iterator(); }
    public String hello() { return "pool"; }
}
