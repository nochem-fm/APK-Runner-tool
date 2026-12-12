package com.google.common.base;

import java.util.Iterator;

/** the app's R8-shrunk guava Splitter: R8 made the private Strategy interface public and had an app class implement it. */
public final class Splitter {
    public interface Strategy { Iterator<String> iterator(Splitter splitter, CharSequence toSplit); }
}
