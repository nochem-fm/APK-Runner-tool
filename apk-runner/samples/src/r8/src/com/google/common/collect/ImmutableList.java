package com.google.common.collect;

/**
 * an app that bundles guava (as Walmobile does): the harness then puts its own guava first. R8 made this method final;
 * copied into the harness's ImmutableList it would break the harness's own subclasses (only members the app's code
 * uses are copied, and never final).
 */
public abstract class ImmutableList {
    public final int size() { return 0; }
}
