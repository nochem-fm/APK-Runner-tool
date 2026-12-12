package com.google.common.base;

/** the app's R8-shrunk guava Joiner: R8 merged another class into it (constructor with a byte, a method guava lacks). */
public final class Joiner {
    private final String r8merged;
    public Joiner(String s, byte classId) { r8merged = s; }
    public String mergedHello() { return "joiner" + r8merged + "ok"; }
}
