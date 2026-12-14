package fr.mapac.app

import android.app.Application
import fr.mapac.app.crash.CrashReporter

class MaPacApp : Application() {
    override fun onCreate() {
        super.onCreate()
        CrashReporter.install(this, BuildConfig.VERSION_NAME)
    }
}
