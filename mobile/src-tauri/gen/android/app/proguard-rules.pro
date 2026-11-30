# Add project specific ProGuard rules here.
# You can control the set of applied configuration files using the
# proguardFiles setting in build.gradle.
#
# For more details, see
#   http://developer.android.com/guide/developing/tools/proguard.html

# If your project uses WebView with JS, uncomment the following
# and specify the fully qualified class name to the JavaScript interface
# class:
#-keepclassmembers class fqcn.of.javascript.interface.for.webview {
#   public *;
#}

# Uncomment this to preserve the line number information for
# debugging stack traces.
#-keepattributes SourceFile,LineNumberTable

# If you keep the line number information, uncomment this to
# hide the original source file name.
#-renamesourcefileattribute SourceFile
# PipeStory companion: the plugin class is loaded by name from Rust, its commands by annotation.
-keep class app.pipestory.companion.** { *; }
-keep class com.journeyapps.barcodescanner.** { *; }

# WorkManager (background sync): its Room database, workers and input mergers are created
# by reflection. Without these, R8 strips WorkDatabase_Impl.<init>() and the release app
# dies at start in androidx.startup.InitializationProvider (v0.5.0 force-close).
-keep class * extends androidx.room.RoomDatabase { <init>(); }
-keep class androidx.work.impl.** { *; }
-keep class * extends androidx.work.ListenableWorker { public <init>(android.content.Context, androidx.work.WorkerParameters); }
-keep class * extends androidx.work.InputMerger { public <init>(); }
-keep class androidx.startup.** { *; }
-keep class * implements androidx.startup.Initializer { public <init>(); }
