"""Project templates for `apkrun dev new`.

light    plain android.* (no Gradle, no SDK licence)                        Kotlin or Java
views    Gradle + AndroidX + Material Components 3 (MaterialToolbar,        Kotlin or Java
         TextInputLayout, MaterialButton, MaterialCardView, Snackbar), DayNight theme
compose  Gradle + Jetpack Compose + Material 3 (Scaffold, TopAppBar,        Kotlin
         OutlinedTextField, Button, Card), Compose BOM

Every library version is in VERSIONS: one place to update them. Strings in English and Hebrew (values-iw), RTL on.
"""
import os

# AGP 8.13 runs on Gradle 8.13+ (the dev kit uses 8.14.3) and compiles against API 36
VERSIONS = {
    "agp": "8.13.2",
    "kotlin": "2.2.21",                  # Kotlin Gradle plugin and the Compose compiler plugin (same version)
    "core-ktx": "1.17.0",
    "appcompat": "1.7.1",
    "material": "1.13.0",                # Material Components for Android (Material 3 themes and widgets)
    "constraintlayout": "2.2.1",
    "activity": "1.11.0",
    "lifecycle": "2.9.4",
    "compose-bom": "2025.10.01",         # Compose UI + Material 3 versions that work together
}
COMPILE_SDK, MIN_SDK, TARGET_SDK = 36, 24, 36


def write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(text)


# ------------------------------------------------------------------ strings shared by the templates
STRINGS = {
    "en": {"app_name": None, "title": "Greeting", "name_hint": "Your name", "greet": "Greet", "hello": "Hello, %1$s!",
           "empty": "Type a name first", "count": "Greetings: %1$d"},
    "iw": {"app_name": None, "title": "ברכה", "name_hint": "השם שלך", "greet": "ברך", "hello": "שלום, %1$s!",
           "empty": "קודם תכתוב שם", "count": "ברכות: %1$d"},
}


def strings_xml(lang, app_name):
    rows = []
    for k, v in STRINGS[lang].items():
        v = app_name if k == "app_name" else v
        v = v.replace("'", "\\'")
        rows.append(f'    <string name="{k}">{v}</string>')
    return '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n' + "\n".join(rows) + "\n</resources>\n"


# ------------------------------------------------------------------ Gradle files
def settings_gradle(name):
    return f"""pluginManagement {{
    repositories {{ google(); mavenCentral(); gradlePluginPortal() }}
}}
dependencyResolutionManagement {{
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {{ google(); mavenCentral() }}
}}
rootProject.name = "{name}"
include(":app")
"""


def root_gradle(compose):
    v = VERSIONS
    return f"""plugins {{
    id("com.android.application") version "{v['agp']}" apply false
    id("org.jetbrains.kotlin.android") version "{v['kotlin']}" apply false
""" + (f"""    id("org.jetbrains.kotlin.plugin.compose") version "{v['kotlin']}" apply false
""" if compose else "") + "}\n"


def app_gradle(pkg, ui, lang):
    v = VERSIONS
    plugins = ['id("com.android.application")']
    if lang == "kotlin": plugins.append('id("org.jetbrains.kotlin.android")')
    if ui == "compose": plugins.append('id("org.jetbrains.kotlin.plugin.compose")')
    if ui == "compose":
        deps = f"""    implementation("androidx.core:core-ktx:{v['core-ktx']}")
    implementation("androidx.activity:activity-compose:{v['activity']}")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:{v['lifecycle']}")
    implementation(platform("androidx.compose:compose-bom:{v['compose-bom']}"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    debugImplementation("androidx.compose.ui:ui-tooling")"""
    else:
        deps = (f"""    implementation("androidx.core:core-ktx:{v['core-ktx']}")
""" if lang == "kotlin" else "") + f"""    implementation("androidx.appcompat:appcompat:{v['appcompat']}")
    implementation("com.google.android.material:material:{v['material']}")
    implementation("androidx.constraintlayout:constraintlayout:{v['constraintlayout']}")
    implementation("androidx.activity:activity:{v['activity']}")"""
    kotlin_opts = """
kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}""" if lang == "kotlin" else ""
    return "plugins {\n" + "".join(f"    {p}\n" for p in plugins) + f"""}}

android {{
    namespace = "{pkg}"
    compileSdk = {COMPILE_SDK}
    defaultConfig {{
        applicationId = "{pkg}"
        minSdk = {MIN_SDK}
        targetSdk = {TARGET_SDK}
        versionCode = 1
        versionName = "1.0"
    }}
    buildTypes {{
        release {{
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }}
    }}
    compileOptions {{
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }}
""" + ("    buildFeatures { compose = true }\n" if ui == "compose" else "") + f"""}}{kotlin_opts}

dependencies {{
{deps}
}}
"""


def manifest(theme, label="@string/app_name"):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application
        android:label="{label}"
        android:supportsRtl="true"
        android:theme="{theme}">
        <activity android:name=".MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""


# ------------------------------------------------------------------ views + Material 3
VIEWS_LAYOUT = """<?xml version="1.0" encoding="utf-8"?>
<androidx.coordinatorlayout.widget.CoordinatorLayout xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:app="http://schemas.android.com/apk/res-auto"
    android:id="@+id/root" android:layout_width="match_parent" android:layout_height="match_parent">

    <LinearLayout android:layout_width="match_parent" android:layout_height="match_parent" android:orientation="vertical">

        <com.google.android.material.appbar.MaterialToolbar
            android:id="@+id/toolbar" android:layout_width="match_parent" android:layout_height="?attr/actionBarSize"
            android:background="?attr/colorPrimaryContainer" app:title="@string/app_name" />

        <com.google.android.material.card.MaterialCardView
            android:layout_width="match_parent" android:layout_height="wrap_content" android:layout_margin="16dp"
            app:cardCornerRadius="16dp">

            <LinearLayout android:layout_width="match_parent" android:layout_height="wrap_content"
                android:orientation="vertical" android:padding="16dp">

                <TextView android:layout_width="wrap_content" android:layout_height="wrap_content"
                    android:text="@string/title" android:textAppearance="?attr/textAppearanceHeadlineSmall" />

                <com.google.android.material.textfield.TextInputLayout
                    style="@style/Widget.Material3.TextInputLayout.OutlinedBox"
                    android:layout_width="match_parent" android:layout_height="wrap_content" android:layout_marginTop="12dp"
                    android:hint="@string/name_hint">
                    <com.google.android.material.textfield.TextInputEditText
                        android:id="@+id/name" android:layout_width="match_parent" android:layout_height="wrap_content"
                        android:inputType="textPersonName" />
                </com.google.android.material.textfield.TextInputLayout>

                <com.google.android.material.button.MaterialButton
                    android:id="@+id/greet" android:layout_width="wrap_content" android:layout_height="wrap_content"
                    android:layout_marginTop="12dp" android:text="@string/greet" app:icon="@android:drawable/ic_menu_send" />

                <TextView android:id="@+id/result" android:layout_width="wrap_content" android:layout_height="wrap_content"
                    android:layout_marginTop="12dp" android:textAppearance="?attr/textAppearanceTitleLarge" />

                <TextView android:id="@+id/count" android:layout_width="wrap_content" android:layout_height="wrap_content"
                    android:textAppearance="?attr/textAppearanceBodyMedium" />
            </LinearLayout>
        </com.google.android.material.card.MaterialCardView>
    </LinearLayout>
</androidx.coordinatorlayout.widget.CoordinatorLayout>
"""

VIEWS_THEME = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <!-- Material 3, light and dark from the system setting. Colors: https://m3.material.io/theme-builder -->
    <style name="Theme.App" parent="Theme.Material3.DayNight.NoActionBar">
        <item name="colorPrimary">@color/seed</item>
    </style>
</resources>
"""

COLORS = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="seed">#3F51B5</color>
</resources>
"""


def views_kotlin(pkg):
    return f"""package {pkg}

import android.os.Bundle
import android.util.Log
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.google.android.material.snackbar.Snackbar
import com.google.android.material.textfield.TextInputEditText

class MainActivity : AppCompatActivity() {{
    private var greetings = 0

    override fun onCreate(savedInstanceState: Bundle?) {{
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        val name = findViewById<TextInputEditText>(R.id.name)
        val result = findViewById<TextView>(R.id.result)
        val count = findViewById<TextView>(R.id.count)
        findViewById<MaterialButton>(R.id.greet).setOnClickListener {{
            val who = name.text?.toString()?.trim().orEmpty()
            if (who.isEmpty()) {{
                Snackbar.make(findViewById(R.id.root), R.string.empty, Snackbar.LENGTH_SHORT).show()
                return@setOnClickListener
            }}
            greetings++
            result.text = getString(R.string.hello, who)
            count.text = getString(R.string.count, greetings)
            Log.i("App", "greeted $who ($greetings)")
        }}
    }}
}}
"""


def views_java(pkg):
    return f"""package {pkg};

import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
import androidx.appcompat.app.AppCompatActivity;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.snackbar.Snackbar;
import com.google.android.material.textfield.TextInputEditText;

public class MainActivity extends AppCompatActivity {{
    private int greetings = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        TextInputEditText name = findViewById(R.id.name);
        TextView result = findViewById(R.id.result);
        TextView count = findViewById(R.id.count);
        MaterialButton greet = findViewById(R.id.greet);
        greet.setOnClickListener(v -> {{
            String who = name.getText() == null ? "" : name.getText().toString().trim();
            if (who.isEmpty()) {{
                Snackbar.make(findViewById(R.id.root), R.string.empty, Snackbar.LENGTH_SHORT).show();
                return;
            }}
            greetings++;
            result.setText(getString(R.string.hello, who));
            count.setText(getString(R.string.count, greetings));
            Log.i("App", "greeted " + who + " (" + greetings + ")");
        }});
    }}
}}
"""


# ------------------------------------------------------------------ Compose + Material 3
def compose_kotlin(pkg):
    return f"""package {pkg}

import android.os.Bundle
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {{
    override fun onCreate(savedInstanceState: Bundle?) {{
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {{ AppTheme {{ GreetingScreen() }} }}
    }}
}}

@Composable
fun AppTheme(content: @Composable () -> Unit) {{
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme(), content = content)
}}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GreetingScreen() {{
    var name by remember {{ mutableStateOf("") }}
    var result by remember {{ mutableStateOf("") }}
    var greetings by remember {{ mutableIntStateOf(0) }}
    val snackbar = remember {{ SnackbarHostState() }}
    val scope = rememberCoroutineScope()
    val hello = stringResource(R.string.hello, name.trim())
    val empty = stringResource(R.string.empty)
    Scaffold(
        topBar = {{ TopAppBar(title = {{ Text(stringResource(R.string.app_name)) }}) }},
        snackbarHost = {{ SnackbarHost(snackbar) }},
    ) {{ padding ->
        Column(Modifier.padding(padding).padding(16.dp).fillMaxSize(), verticalArrangement = Arrangement.spacedBy(12.dp)) {{
            Card(Modifier.fillMaxWidth()) {{
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {{
                    Text(stringResource(R.string.title), style = MaterialTheme.typography.headlineSmall)
                    OutlinedTextField(
                        value = name, onValueChange = {{ name = it }},
                        label = {{ Text(stringResource(R.string.name_hint)) }},
                        singleLine = true, modifier = Modifier.fillMaxWidth().testTag("name"),
                    )
                    Button(modifier = Modifier.testTag("greet"), onClick = {{
                        if (name.isBlank()) {{
                            scope.launch {{ snackbar.showSnackbar(empty) }}
                        }} else {{
                            greetings++
                            result = hello
                            Log.i("App", "greeted ${{name.trim()}} ($greetings)")
                        }}
                    }}) {{ Text(stringResource(R.string.greet)) }}
                    if (result.isNotEmpty()) {{
                        Text(result, style = MaterialTheme.typography.titleLarge, modifier = Modifier.testTag("result"))
                        Text(stringResource(R.string.count, greetings), style = MaterialTheme.typography.bodyMedium)
                    }}
                }}
            }}
        }}
    }}
}}

@Preview(showBackground = true)
@Composable
fun GreetingPreview() {{ AppTheme {{ GreetingScreen() }} }}
"""


# ------------------------------------------------------------------ light (no Gradle)
def light_code(pkg, lang):
    if lang == "kotlin":
        return f"""package {pkg}

import android.app.Activity
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.EditText
import android.widget.TextView

class MainActivity : Activity() {{
    private var greetings = 0

    override fun onCreate(savedInstanceState: Bundle?) {{
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        val name = findViewById<EditText>(R.id.name)
        val result = findViewById<TextView>(R.id.result)
        findViewById<Button>(R.id.greet).setOnClickListener {{
            val who = name.text.toString().trim()
            if (who.isEmpty()) {{ result.setText(R.string.empty); return@setOnClickListener }}
            greetings++
            result.text = getString(R.string.hello, who) + "  " + getString(R.string.count, greetings)
            Log.i("App", "greeted $who ($greetings)")
        }}
    }}
}}
"""
    return f"""package {pkg};

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

public class MainActivity extends Activity {{
    private int greetings = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {{
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        final EditText name = findViewById(R.id.name);
        final TextView result = findViewById(R.id.result);
        ((Button) findViewById(R.id.greet)).setOnClickListener(v -> {{
            String who = name.getText().toString().trim();
            if (who.isEmpty()) {{ result.setText(R.string.empty); return; }}
            greetings++;
            result.setText(getString(R.string.hello, who) + "  " + getString(R.string.count, greetings));
            Log.i("App", "greeted " + who + " (" + greetings + ")");
        }});
    }}
}}
"""


LIGHT_LAYOUT = """<?xml version="1.0" encoding="utf-8"?>
<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:layout_width="match_parent" android:layout_height="match_parent"
    android:orientation="vertical" android:padding="24dp">
    <TextView android:layout_width="wrap_content" android:layout_height="wrap_content"
        android:text="@string/title" android:textSize="22sp" />
    <EditText android:id="@+id/name" android:layout_width="match_parent" android:layout_height="wrap_content"
        android:hint="@string/name_hint" android:inputType="textPersonName" />
    <Button android:id="@+id/greet" android:layout_width="wrap_content" android:layout_height="wrap_content"
        android:text="@string/greet" />
    <TextView android:id="@+id/result" android:layout_width="wrap_content" android:layout_height="wrap_content"
        android:textSize="20sp" android:paddingTop="12dp" />
</LinearLayout>
"""

SCENARIO = """{"scenarios": [
 {"name": "type a name, tap Greet, the greeting shows it", "steps": [
   {"op": "launch_main"},
   {"op": "set_text", "id": "name", "value": "Dana"},
   {"op": "click", "id": "greet"},
   {"op": "assert_log", "contains": "greeted Dana (1)"}
 ]}
]}
"""


def create(d, pkg, name, ui, lang):
    """Write the project; returns a one-line description."""
    if ui == "compose" and lang != "kotlin":
        raise ValueError("Compose is Kotlin only: use --lang kotlin")
    if ui == "light":
        write(os.path.join(d, "AndroidManifest.xml"), manifest("@android:style/Theme.Material.Light.DarkActionBar").replace(
            "<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\">",
            f"<manifest xmlns:android=\"http://schemas.android.com/apk/res/android\" package=\"{pkg}\" "
            "android:versionCode=\"1\" android:versionName=\"1.0\">"))
        res, code = os.path.join(d, "res"), os.path.join(d, "src", *pkg.split("."))
        write(os.path.join(res, "layout", "activity_main.xml"), LIGHT_LAYOUT)
        write(os.path.join(code, "MainActivity." + ("kt" if lang == "kotlin" else "java")), light_code(pkg, lang))
    else:
        write(os.path.join(d, "settings.gradle.kts"), settings_gradle(name))
        write(os.path.join(d, "build.gradle.kts"), root_gradle(ui == "compose"))
        write(os.path.join(d, "gradle.properties"),
              "android.useAndroidX=true\nandroid.nonTransitiveRClass=true\norg.gradle.jvmargs=-Xmx3g -Dfile.encoding=UTF-8\n"
              "org.gradle.caching=true\nkotlin.code.style=official\n")
        write(os.path.join(d, ".gitignore"), "build/\n.gradle/\nlocal.properties\nbuild-gradle.log\n*.apk\n")
        app = os.path.join(d, "app")
        write(os.path.join(app, "build.gradle.kts"), app_gradle(pkg, ui, lang))
        write(os.path.join(app, "proguard-rules.pro"), "# rules for R8 in release builds (isMinifyEnabled = true)\n")
        main = os.path.join(app, "src", "main")
        res, code = os.path.join(main, "res"), os.path.join(main, "java", *pkg.split("."))
        if ui == "compose":
            write(os.path.join(main, "AndroidManifest.xml"), manifest("@android:style/Theme.Material.Light.NoActionBar"))
            write(os.path.join(code, "MainActivity.kt"), compose_kotlin(pkg))
        else:
            write(os.path.join(main, "AndroidManifest.xml"), manifest("@style/Theme.App"))
            write(os.path.join(res, "layout", "activity_main.xml"), VIEWS_LAYOUT)
            write(os.path.join(res, "values", "themes.xml"), VIEWS_THEME)
            write(os.path.join(res, "values", "colors.xml"), COLORS)
            write(os.path.join(code, "MainActivity." + ("kt" if lang == "kotlin" else "java")),
                  views_kotlin(pkg) if lang == "kotlin" else views_java(pkg))
    write(os.path.join(res, "values", "strings.xml"), strings_xml("en", name))
    write(os.path.join(res, "values-iw", "strings.xml"), strings_xml("iw", name))
    write(os.path.join(d, "scenarios.json"), SCENARIO)
    return {"light": "light (no Gradle)", "views": "Gradle + Material 3 (views)", "compose": "Gradle + Compose Material 3"}[ui] + f", {lang}"
