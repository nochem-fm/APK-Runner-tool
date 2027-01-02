Run: https://github.com/nochem-fm/APK-Runner-tool/actions/runs/53268038667  
Written: 2027-01-02T07:56:37Z  
Robolectric jobs: success, emulator job: success

## apkrun corpus: 40 apps, 327 pass, 9 fail, 40 warn, 6 skip

3 result(s) point at the tool rather than the app (categories flaky, hang, harness, harness-reentry, jvm_crash, not_run, play-services, simulator-limit, a FAIL with no app frame, or a screen the emulator opened).

| app | pass | fail | warn | skip | tool-suspect |
|---|---|---|---|---|---|
| agrigolo.opendrummer | 4 | 0 | 0 | 0 | 0 |
| com.aurora.adroid | 17 | 0 | 0 | 0 | 0 |
| com.denytheflowerpot.scrunch | 4 | 0 | 1 | 0 | 0 |
| com.example.muzei.muzeiapod | 2 | 0 | 0 | 0 | 0 |
| com.helddertierwelt.mentalmath | 11 | 0 | 0 | 0 | 0 |
| com.iakmds.librecamera | 6 | 0 | 1 | 2 | 0 |
| com.kokkle.gamevirusattack | 1 | 1 | 0 | 0 | 1 |
| com.mostafa.brickblast | 6 | 0 | 0 | 0 | 0 |
| com.nima.taskmanager | 5 | 0 | 0 | 0 | 0 |
| com.pep1lo.bakerspercentagecalculator | 9 | 0 | 0 | 0 | 0 |
| com.sidhant.blocksort | 3 | 0 | 1 | 1 | 0 |
| com.swatian.oceannex.free | 9 | 0 | 16 | 0 | 0 |
| com.szchoiceway.aios.bridge | 5 | 1 | 0 | 0 | 1 |
| com.theworld.help.cbtandroid | 4 | 0 | 0 | 0 | 0 |
| com.tht.k3pler | 3 | 0 | 0 | 0 | 0 |
| com.yacgroup.yacguide | 21 | 0 | 4 | 0 | 0 |
| de.clio.audiobook | 8 | 1 | 1 | 0 | 0 |
| de.kaffeemitkoffein.feinstaubwidget | 12 | 0 | 1 | 0 | 0 |
| de.ktran.anno1404warenrechner | 3 | 0 | 1 | 0 | 0 |
| de.paradox.screenshotassistant | 13 | 0 | 0 | 0 | 0 |
| io.github.jcastell7.modernt9 | 5 | 0 | 0 | 0 | 0 |
| it.rfmariano.stet | 4 | 0 | 0 | 0 | 0 |
| me.billdietrich.fake_contacts | 1 | 0 | 0 | 1 | 0 |
| net.asksakis.massdroidv2 | 29 | 1 | 2 | 1 | 0 |
| net.gsantner.markor | 18 | 0 | 1 | 0 | 0 |
| net.nitroshare.android | 7 | 1 | 1 | 0 | 0 |
| net.pgaskin.cmus.android | 4 | 1 | 2 | 0 | 0 |
| net.phbwt.paperwork | 13 | 0 | 0 | 0 | 0 |
| nodomain.freeyourgadget.internethelper | 9 | 0 | 0 | 0 | 0 |
| org.c3lingo.audio | 6 | 0 | 1 | 0 | 0 |
| org.decsync.flym | 27 | 0 | 1 | 0 | 0 |
| org.fcitx.fcitx5.android.plugin.jyutping | 2 | 0 | 0 | 0 | 0 |
| org.ligi.materialteatimer | 6 | 0 | 0 | 0 | 0 |
| org.onedroid.radiowave | 5 | 0 | 0 | 1 | 0 |
| org.scoutant.blokish | 6 | 0 | 0 | 0 | 0 |
| org.sge.haltestellenanzeige | 8 | 0 | 0 | 0 | 0 |
| rocks.poopjournal.flashy | 9 | 3 | 1 | 0 | 0 |
| space.nish.stlviewer | 4 | 0 | 0 | 0 | 0 |
| tech.ula | 6 | 0 | 2 | 0 | 1 |
| vocabletrainer.heinecke.aron.vocabletrainer | 12 | 0 | 3 | 0 | 0 |

### Tool-suspect results

- **com.kokkle.gamevirusattack** activity com.kokkle.gametowerdefense.AndroidLauncher (exported, LAUNCHER): opens on the emulator (java.lang.ExceptionInInitializerError)
- **com.szchoiceway.aios.bridge** accessibility service .DaemonService (bound as the system does): no app frame in the stack (java.lang.IllegalArgumentException: object is not an instance of declaring class)
- **tech.ula** activity .MainActivity (exported, LAUNCHER): opens on the emulator (FLAKY: failed on the first run, PASSED when run again alone in a new JVM. Intermittent: a race or timing bug of the app, or the first result)

### Emulator: 8 app(s) run, 0 where the emulator itself failed

| app | why it was picked | image | emulator | app on the device | time |
|---|---|---|---|---|---|
| com.iakmds.librecamera | emulator first: Flutter app: its screens are run by native c | default | ok | ran on the device: installed, started, screen shown, no crash | 12 s |
| com.kokkle.gamevirusattack | 1 tool-suspect result(s) in Robolectric | default | ok | ran on the device: installed, started, screen shown, no crash | 18 s |
| com.pep1lo.bakerspercentagecalculator | control: passed in Robolectric | default | ok | ran on the device: installed, started, screen shown, no crash | 12 s |
| com.sidhant.blocksort | emulator first: Flutter app: its screens are run by native c | default | ok | ran on the device: installed, started, screen shown, no crash | 15 s |
| com.szchoiceway.aios.bridge | 1 tool-suspect result(s) in Robolectric | default | ok | ran on the device: installed, started, screen shown, no crash | 12 s |
| me.billdietrich.fake_contacts | emulator first: Flutter app: its screens are run by native c | default | ok | ran on the device: installed, started, screen shown, no crash | 12 s |
| net.gsantner.markor | control: passed in Robolectric | default | ok | ran on the device: installed, started, screen shown, no crash | 12 s |
| tech.ula | 1 tool-suspect result(s) in Robolectric | default | ok | ran on the device: installed, started, screen shown, no crash | 23 s |
- **com.iakmds.librecamera** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 1 not checked
- **com.kokkle.gamevirusattack** Robolectric FAIL/WARN screens on the real device: 1 tool, 0 app, 0 not checked
- **com.pep1lo.bakerspercentagecalculator** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 0 not checked
- **com.sidhant.blocksort** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 1 not checked
- **com.szchoiceway.aios.bridge** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 0 not checked
- **me.billdietrich.fake_contacts** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 0 not checked
- **net.gsantner.markor** Robolectric FAIL/WARN screens on the real device: 0 tool, 0 app, 1 not checked
- **tech.ula** Robolectric FAIL/WARN screens on the real device: 2 tool, 0 app, 0 not checked

### Stacks (tool-suspect results, and apps that did not start)

<details><summary>com.kokkle.gamevirusattack activity com.kokkle.gametowerdefense.AndroidLauncher (exported, LAUNCHER)</summary>

```
java.lang.ExceptionInInitializerError
	at java.base/java.lang.Class.forName0(Native Method)
	at java.base/java.lang.Class.forName(Class.java:423)
	at java.base/java.lang.Class.forName(Class.java:414)
	at apkrun.Harness.load(Harness.java:2659)
	at apkrun.Harness.launch(Harness.java:790)
	at apkrun.Harness.step(Harness.java:644)
	at apkrun.Harness.run(Harness.java:519)
	at java.base/java.util.concurrent.FutureTask.run(FutureTask.java:317)
	at java.base/java.util.concurrent.ThreadPoolExecutor.runWorker(ThreadPoolExecutor.java:1144)
	at java.base/java.util.concurrent.ThreadPoolExecutor$Worker.run(ThreadPoolExecutor.java:642)
	at java.base/java.lang.Thread.run(Thread.java:1583)
  ...
Caused by: com.badlogic.gdx.utils.GdxRuntimeException: Couldn't load shared library 'libgdx64.so' for target: Linux, 64-bit
	at com.badlogic.gdx.utils.SharedLibraryLoader.load(Unknown Source)
	at com.badlogic.gdx.utils.GdxNativesLoader.load(Unknown Source)
	at com.badlogic.gdx.backends.android.AndroidApplication.<clinit>(Unknown Source)
  ...
Caused by: com.badlogic.gdx.utils.GdxRuntimeException: Unable to read file for extraction: libgdx64.so
	at com.badlogic.gdx.utils.SharedLibraryLoader.readFile(Unknown Source)
	at com.badlogic.gdx.utils.SharedLibraryLoader.loadFile(Unknown Source)
	... 33 more
note: 31 class(es) declared a max stack/locals smaller than their code uses (dex->jar conversion); recomputed, otherwise the JVM aborts. Examples: ['com/badlogic/gdx/Version.class', 'com/badlogic/gdx/backends/android/AndroidVisibilityListener.class', 'com/badlogic/gdx/files/FileHandle.class']
note: the app names Android classes newer than the API 34 framework used here (it calls them only on newer phones); empty stand-ins were added so the JVM can load the classes that mention them: Fragment, FragmentActivity
note: 12 Java resource file(s) of the APK (read with ClassLoader.getResource, e.g. threetenbp's time-zone database) copied into the converted jar
```
</details>

<details><summary>com.szchoiceway.aios.bridge accessibility service .DaemonService (bound as the system does)</summary>

```
java.lang.IllegalArgumentException: object is not an instance of declaring class
	at java.base/jdk.internal.reflect.DirectMethodHandleAccessor.checkReceiver(DirectMethodHandleAccessor.java:197)
	at java.base/jdk.internal.reflect.DirectMethodHandleAccessor.invoke(DirectMethodHandleAccessor.java:99)
	at java.base/java.lang.reflect.Method.invoke(Method.java:580)
	at apkrun.Harness.bindSystemService(Harness.java:1146)
	at apkrun.Harness.step(Harness.java:748)
	at apkrun.Harness.run(Harness.java:519)
	at java.base/java.util.concurrent.FutureTask.run(FutureTask.java:317)
	at java.base/java.util.concurrent.ThreadPoolExecutor.runWorker(ThreadPoolExecutor.java:1144)
	at java.base/java.util.concurrent.ThreadPoolExecutor$Worker.run(ThreadPoolExecutor.java:642)
	at java.base/java.lang.Thread.run(Thread.java:1583)
note: 2 class(es) had method bodies where dex2jar's `new` types differ from enjarify (R8 constructor inlining, e.g. enums); those bodies were taken from enjarify: ['com/google/android/material/internal/CollapsingTextHelper.class', 'com/google/android/material/chip/ChipDrawable.class']
note: 50 class(es) declared a max stack/locals smaller than their code uses (dex->jar conversion); recomputed, otherwise the JVM aborts. Examples: ['androidx/appcompat/app/ResourcesFlusher.class', 'androidx/appcompat/app/TwilightManager.class', 'androidx/appcompat/widget/AppCompatTextViewAutoSizeHelper.cl
```
</details>

<details><summary>tech.ula activity .MainActivity (exported, LAUNCHER)</summary>

```
FLAKY: failed on the first run, PASSED when run again alone in a new JVM. Intermittent: a race or timing bug of the app, or the first result depended on an earlier scenario in the same JVM (a tool effect). Run it again or check it on the emulator before reporting it either way. First failure:
java.lang.NullPointerException: Cannot invoke "androidx.lifecycle.ReportFragment.setProcessListener(androidx.lifecycle.ReportFragment$ActivityInitializationListener)" because the return value of "androidx.lifecycle.ReportFragment.get(android.app.Activity)" is null
	at androidx.lifecycle.ProcessLifecycleOwner$3.onActivityCreated(Unknown Source)
	at android.app.Application.dispatchActivityCreated(Application.java:368)
	at android.app.Activity.dispatchActivityCreated(Activity.java:1420)
	at android.app.Activity.onCreate(Activity.java:1720)
	at androidx.activity.ComponentActivity.onCreate(Unknown Source)
	at androidx.fragment.app.FragmentActivity.onCreate(Unknown Source)
	at androidx.appcompat.app.AppCompatActivity.onCreate(Unknown Source)
	at tech.ula.MainActivity.onCreate(Unknown Source)
	at android.app.Activity.performCreate(Activity.java:8595)
	at android.app.Activity.performCreate(Activity.java:8573)
note: the app names Android classes newer than the API 34 framework used here (it calls them only on newer phones); empty stand-ins were added so the JVM can load the classes that mention them: Keep, VisibleForTesting
note: 845 app class(es) R8 had put in the kotlin.* package (they call android.*) were moved to apkrun_relocated.kotlin.*: Robolectric loads kotlin.* outside its sandbox, which broke them (LinkageError). Examples: ['kotlin/reflect/KTypeProjection$Companion', 'kotlin/UninitializedPropertyAccessException', '
note: 180 Java resource file(s) of the APK (read with ClassLoader.getResource, e.g. threetenbp's time-zone database) copied into the converted jar
note: 4 Java service file(s) of the APK (META-INF/services, read by ServiceLoader: e.g. kotlinx coroutines' Main dispatcher) copied into the converted jar
```
</details>

