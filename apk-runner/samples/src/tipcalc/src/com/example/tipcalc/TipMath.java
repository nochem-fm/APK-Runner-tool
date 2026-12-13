package com.example.tipcalc;

/** Plain Java: the Kotlin activity calls it (a mixed Java + Kotlin build). Amounts are in agorot/cents. */
public final class TipMath {
    private TipMath() {}

    /** Tip for the bill, rounded to the nearest cent. */
    public static long tipCents(long billCents, int percent) {
        if (billCents < 0 || percent < 0) throw new IllegalArgumentException("negative input");
        return Math.round(billCents * percent / 100.0);
    }

    /** What each person pays: (bill + tip) / people, rounded UP so the total is covered. */
    public static long perPersonCents(long billCents, int percent, int people) {
        if (people <= 0) throw new IllegalArgumentException("people must be at least 1");
        long total = billCents + tipCents(billCents, percent);
        return (total + people - 1) / people;
    }

    public static String format(long cents) {
        return String.format(java.util.Locale.US, "%d.%02d", cents / 100, cents % 100);
    }
}
