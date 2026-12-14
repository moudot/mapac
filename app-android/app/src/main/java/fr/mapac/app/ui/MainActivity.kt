package fr.mapac.app.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import fr.mapac.app.crash.CrashReporter

class MainActivity : ComponentActivity() {
    // Le ViewModel n'est créé qu'une fois l'écran de plantage fermé : un plantage au démarrage ne boucle pas avant l'affichage de la trace.
    private val vm: AppVm by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaPacTheme {
                var crash by remember { mutableStateOf(CrashReporter.read(this)) }
                val c = crash
                if (c != null) CrashScreen(c) { CrashReporter.clear(this); crash = null } else AppRoot(vm)
            }
        }
    }
}
