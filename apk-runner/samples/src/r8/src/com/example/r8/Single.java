package com.example.r8;

/** like a Kotlin `object`: R8 removes the constructor that only calls Object's (strip_init.txt) and keeps `new Single()`. */
public final class Single {
    public static final Single INSTANCE = new Single();
    private Single() { super(); }
    public String hello() { return "R8 sample"; }
}
