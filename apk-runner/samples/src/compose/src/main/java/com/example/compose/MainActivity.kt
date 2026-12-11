package com.example.compose

import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTagsAsResourceId
import androidx.compose.ui.unit.dp

/** One Compose screen: a title, a text field, a Go button and a greeting. Every element has a testTag, and
 *  testTagsAsResourceId makes the tags resource ids on a device, so one scenario file (scenarios/compose.json)
 *  finds the same elements in Robolectric (semantics tree) and on the emulator (uiautomator). */
class MainActivity : ComponentActivity() {
    @OptIn(ExperimentalComposeUiApi::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize().semantics { testTagsAsResourceId = true }) {
                    var name by remember { mutableStateOf("") }
                    var greeting by remember { mutableStateOf("") }
                    Column(Modifier.padding(24.dp)) {
                        Text("Hello Compose", Modifier.testTag("title"))
                        OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Name") },
                            modifier = Modifier.testTag("input"))
                        Button(onClick = {
                            Log.i("ComposeApp", "clicked with $name")
                            greeting = "Hi $name"
                        }, modifier = Modifier.testTag("go")) { Text("Go") }
                        Text(greeting, Modifier.testTag("greeting"))
                    }
                }
            }
        }
    }
}
