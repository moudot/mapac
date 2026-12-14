package fr.mapac.app.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import fr.mapac.app.R

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Composable
fun AppRoot(vm: AppVm) {
    val snack = remember { SnackbarHostState() }
    LaunchedEffect(vm.message) { vm.message?.let { snack.showSnackbar(it); vm.message = null } }
    Box(Modifier.fillMaxSize()) {
        when (vm.screen) {
            Screen.Loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
            Screen.Setup -> SetupScreen(vm)
            Screen.Login -> LoginScreen(vm)
            Screen.ChangePassword -> ChangePasswordScreen(vm)
            Screen.Panel -> PanelScreen(vm)
        }
        SnackbarHost(snack, Modifier.align(Alignment.BottomCenter).systemBarsPadding().padding(bottom = 72.dp))
    }
}

@Composable
private fun AuthPage(title: String, subtitle: String, content: @Composable ColumnScope.() -> Unit) {
    val b = LocalBrand.current
    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).imePadding().verticalScroll(rememberScrollState())) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 36.dp, bottomEnd = 36.dp)).background(b.header)
            .statusBarsPadding().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
            AppLogo(88.dp)
            Text("Ma PAC", color = b.onHeader, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Text("Ta pompe à chaleur, simplement", color = b.onHeader.copy(alpha = 0.8f), style = MaterialTheme.typography.bodyMedium)
        }
        Column(Modifier.padding(16.dp).navigationBarsPadding()) {
            MCard {
                Text(title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(subtitle, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                content()
            }
        }
    }
}

/** Logo de l'appli (mêmes calques que l'icône adaptative). */
@Composable
fun AppLogo(size: Dp) {
    Box(Modifier.size(size).clip(RoundedCornerShape(size * 0.3f))) {
        Image(painterResource(R.drawable.ic_launcher_background), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        Image(painterResource(R.drawable.ic_launcher_foreground), "Ma PAC", Modifier.fillMaxSize().scale(1.35f))
    }
}

@Composable
fun SetupScreen(vm: AppVm) {
    var domain by rememberSaveable { mutableStateOf(vm.serverUrl.removePrefix("https://").trimEnd('/')) }
    var token by remember { mutableStateOf("") }
    AuthPage("1. Serveur", "Saisis le nom de domaine de ton serveur Ma PAC (HTTPS obligatoire) et le jeton d'appairage " +
            "affiché par « sudo mapac-admin init ».") {
        Field("Nom de domaine (ex. pac.exemple.fr)", domain, { domain = it })
        Field("Jeton d'appairage", token, { token = it }, password = true)
        Button({ vm.pair(domain, token) }, enabled = !vm.busy, modifier = Modifier.fillMaxWidth().height(50.dp)) { Text("Valider") }
        if (vm.busy) CircularProgressIndicator()
    }
}

@Composable
fun LoginScreen(vm: AppVm) {
    var user by rememberSaveable { mutableStateOf("") }
    var pw by remember { mutableStateOf("") }
    AuthPage("2. Connexion", "Serveur : ${vm.serverUrl}") {
        Field("Identifiant", user, { user = it })
        Field("Mot de passe", pw, { pw = it }, password = true)
        Button({ vm.login(user, pw) }, enabled = !vm.busy && user.isNotBlank() && pw.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
            Text("Se connecter")
        }
        TextButton({ vm.forgetServer() }) { Text("Changer de serveur (nouvel appairage)") }
    }
}

@Composable
fun ChangePasswordScreen(vm: AppVm) {
    var old by remember { mutableStateOf("") }
    var new by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf("") }
    AuthPage("Nouveau mot de passe", "Première connexion : choisis ton propre mot de passe " +
            "(12 caractères minimum, au moins 3 types parmi minuscules, majuscules, chiffres, symboles).") {
        Field("Mot de passe actuel", old, { old = it }, password = true)
        Field("Nouveau mot de passe", new, { new = it }, password = true)
        Field("Confirmation", confirm, { confirm = it }, password = true)
        Button({ vm.changePassword(old, new, confirm) }, enabled = !vm.busy && new.length >= 12, modifier = Modifier.fillMaxWidth()) {
            Text("Enregistrer")
        }
        TextButton({ vm.logout() }) { Text("Se déconnecter") }
    }
}
