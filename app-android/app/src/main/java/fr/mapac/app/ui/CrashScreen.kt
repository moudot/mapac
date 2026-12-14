package fr.mapac.app.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Affichée au relancement après un plantage : trace (sans secret) à copier et à transmettre. */
@Composable
fun CrashScreen(trace: String, onContinue: () -> Unit) {
    val ctx = LocalContext.current
    var copied by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
        Header("L'appli s'est arrêtée", "Copie la trace ci-dessous et envoie-la pour qu'on corrige le problème.")
        Column(Modifier.weight(1f).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Cette trace ne contient ni mot de passe, ni jeton, ni adresse de serveur. Elle n'a été envoyée nulle part.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            MCard(Modifier.weight(1f), pad = 12.dp) {
                SelectionContainer {
                    Text(trace, Modifier.fillMaxSize().verticalScroll(rememberScrollState()), fontFamily = FontFamily.Monospace, fontSize = 11.sp,
                        lineHeight = 14.sp)
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button({
                    val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    cm.setPrimaryClip(ClipData.newPlainText("Trace Ma PAC", trace)); copied = true
                }, Modifier.weight(1f).height(50.dp)) { Text(if (copied) "Copiée ✓" else "Copier la trace") }
                OutlinedButton(onContinue, Modifier.weight(1f).height(50.dp)) { Text("Continuer") }
            }
        }
    }
}
