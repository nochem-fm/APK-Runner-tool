package com.example.tipcalc

import android.app.Activity
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.EditText
import android.widget.TextView

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.main)
        val bill = findViewById<EditText>(R.id.bill)
        val percent = findViewById<EditText>(R.id.percent)
        val people = findViewById<EditText>(R.id.people)
        val result = findViewById<TextView>(R.id.result)
        findViewById<Button>(R.id.calc).setOnClickListener {
            val cents = parseCents(bill.text.toString())
            val pct = percent.text.toString().toIntOrNull()
            val n = people.text.toString().toIntOrNull()
            result.text = when {
                cents == null || pct == null || n == null || n < 1 -> getString(R.string.bad_input)
                else -> getString(R.string.each_pays, TipMath.format(TipMath.perPersonCents(cents, pct, n)))
            }
            Log.i("TipCalc", "result=${result.text}")
        }
    }

    /** "120", "120.5", "120.50" -> cents; anything else -> null */
    private fun parseCents(s: String): Long? {
        val m = Regex("""^\s*(\d{1,9})(?:[.,](\d{1,2}))?\s*$""").find(s) ?: return null
        val frac = m.groupValues[2].padEnd(2, '0')
        return m.groupValues[1].toLong() * 100 + frac.toLong()
    }
}
