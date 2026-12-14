@file:OptIn(ExperimentalMaterial3Api::class)

package fr.mapac.app.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.RoundedCornerShape
import fr.mapac.app.net.Versions
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Logout
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import fr.mapac.app.net.Status

data class TabDef(val key: String, val label: String, val icon: ImageVector)

fun tabsFor(isAdmin: Boolean): List<TabDef> = buildList {
    add(TabDef("home", "Accueil", Icons.Outlined.Home))
    add(TabDef("scenarios", "Scénarios", Icons.Outlined.CalendarMonth))
    add(TabDef("conso", "Conso", Icons.Outlined.BarChart))
    if (isAdmin) add(TabDef("admin", "Réglages", Icons.Outlined.Settings))
}

/** Cadre commun : barre de navigation basse (icônes + libellés), fond gris très clair. */
@Composable
fun PanelFrame(tabs: List<TabDef>, selected: Int, onSelect: (Int) -> Unit, busy: Boolean = false, content: @Composable () -> Unit) {
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        contentWindowInsets = WindowInsets(0),
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surface, tonalElevation = 0.dp) {
                tabs.forEachIndexed { i, t ->
                    NavigationBarItem(selected = selected == i, onClick = { onSelect(i) }, icon = { Icon(t.icon, null) },
                        label = { Text(t.label, fontWeight = if (selected == i) FontWeight.SemiBold else FontWeight.Normal) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = MaterialTheme.colorScheme.primary, selectedTextColor = MaterialTheme.colorScheme.primary,
                            indicatorColor = MaterialTheme.colorScheme.primaryContainer,
                            unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant, unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant))
                }
            }
        },
    ) { pad ->
        Box(Modifier.padding(bottom = pad.calculateBottomPadding()).fillMaxSize()) {
            content()
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth().statusBarsPadding(), color = LocalBrand.current.yellow, trackColor = LocalBrand.current.header)
        }
    }
}

@Composable
fun PanelScreen(vm: AppVm) {
    val user = vm.user
    val tabs = tabsFor(user?.isAdmin == true)
    val askNotif = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= 33) askNotif.launch(Manifest.permission.POST_NOTIFICATIONS)
        vm.refreshStatus()
    }
    val sel = vm.tab.coerceIn(0, tabs.lastIndex)
    PanelFrame(tabs, sel, { vm.tab = it }, vm.busy) {
        when (tabs[sel].key) {
            "scenarios" -> ScenariosTab(vm)
            "conso" -> ConsoTab(vm)
            "admin" -> AdminTab(vm)
            else -> HomeTab(vm)
        }
    }
}

/** Actions de l'écran d'accueil (séparées de l'état pour les captures). */
class HomeActions(
    val refresh: () -> Unit = {}, val logout: () -> Unit = {}, val configure: () -> Unit = {},
    val manual: (Double, Boolean) -> Unit = { _, _ -> }, val resume: () -> Unit = {},
    val manualUntil: (Double, String) -> Unit = { _, _ -> }, val timedManualSupported: Boolean? = null,
    val power: (heating: Boolean?, dhw: Boolean?) -> Unit = { _, _ -> },
    val thresholds: (Double, Double, Int) -> Unit = { _, _, _ -> },
    val retry: () -> Unit = {},
)

@Composable
fun HomeTab(vm: AppVm) {
    // 1.2.9 : relecture à chaque retour au premier plan, chaque minute, et juste après le prochain changement
    androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_RESUME) { vm.refreshStatus() }
    LaunchedEffect(Unit) { while (true) { kotlinx.coroutines.delay(60_000); vm.refreshStatus() } }
    val nextAt = vm.status?.nextChangeAt
    LaunchedEffect(nextAt) {
        if (nextAt != null) {
            val wait = nextAt * 1000 - System.currentTimeMillis() + 20_000
            if (wait > 0) { kotlinx.coroutines.delay(wait.toLong()); vm.refreshStatus() }
        }
    }
    val tabs = tabsFor(vm.user?.isAdmin == true)
    HomeContent(vm.user?.username.orEmpty(), vm.status, vm.user?.isAdmin == true, vm.user?.isSuper == true, vm.busy, error = vm.statusError, outdated = vm.outdated, act = HomeActions(
        refresh = { vm.refreshStatus(force = true) }, logout = { vm.logout() },
        configure = { vm.adminPage = "ariston"; vm.tab = tabs.indexOfFirst { it.key == "admin" }.coerceAtLeast(0) },
        manual = { t, next -> vm.launch("Consigne envoyée.") { manual(t, next); vm.refreshStatus() } },
        manualUntil = { t, u -> vm.launch("Consigne envoyée.") { manualUntil(t, u); vm.refreshStatus() } },
        timedManualSupported = vm.serverVersion?.let { !Versions.isOlder(it, "1.2.4") },
        resume = { vm.launch("Scénarios repris.") { resume(); vm.refreshStatus() } },
        power = { h, d -> vm.launch("Demande envoyée à la pompe à chaleur.") { setPower(h, d); vm.refreshStatus() } },
        retry = { vm.retryStatus() },
        thresholds = { a, b, c -> vm.launch("Seuils enregistrés.") { updateSettings(mapOf("pressure_min" to a, "pressure_max" to b, "pressure_interval_min" to c)); vm.refreshStatus() } },
    ))
}

@Composable
fun HomeContent(username: String, st: Status?, isAdmin: Boolean, isSuper: Boolean, busy: Boolean, act: HomeActions,
                error: String? = null, outdated: Boolean = false) {
    val b = LocalBrand.current
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        val measured = st?.state?.measured
        Header("Bonjour ${username.ifBlank { "!" }}${if (username.isBlank()) "" else " !"}",
            subtitle = if (measured != null) "Il fait ${Fmt.temp(measured)} à la maison" else "Pilotage de ta pompe à chaleur",
            actions = {
                IconButton(act.refresh) { Icon(Icons.Outlined.Refresh, "Actualiser", tint = b.onHeader) }
                IconButton(act.logout) { Icon(Icons.AutoMirrored.Outlined.Logout, "Se déconnecter", tint = b.onHeader) }
            })
        when {
            st == null && error != null -> Column(Modifier.padding(16.dp)) {
                Section("Accueil indisponible", icon = Icons.Outlined.CloudOff) {
                    Text(error, style = MaterialTheme.typography.bodyMedium)
                    Button(act.retry) { Text("Réessayer") }
                }
            }
            st == null -> Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
            !st.aristonConfigured -> Column(Modifier.padding(16.dp)) { NotConfigured(isSuper, act.configure) }
            else -> {
                VSpace(16.dp)
                InfoCarousel(st)
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    if (outdated) OutdatedCard()
                    Warnings(st)
                    SetpointCard(st, busy, act)
                    if (!outdated) { HeatingCard(st, act); DhwCard(st, act) }
                    PressureCard(st, isAdmin, act)
                    st.state?.at?.let {
                        Text("Lu le ${Fmt.dateTime(it)} · installation ${st.installation?.name ?: ""}", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 8.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun InfoCarousel(st: Status) {
    val s = st.state
    val b = LocalBrand.current
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        item { BandCard(b.yellow, Icons.Outlined.Thermostat, "Intérieur", Fmt.temp(s?.measured), "consigne ${Fmt.temp(s?.desired)}") }
        item {
            BandCard(b.green, Icons.Outlined.WaterDrop, "Eau chaude", Fmt.temp(s?.dhwStorage ?: s?.dhw),
                if (s?.dhwStorage != null) "consigne ${Fmt.temp(s.dhw)}" else "consigne")
        }
        item { BandCard(b.yellow, Icons.Outlined.Cloud, "Extérieur", Fmt.temp(s?.outside), s?.zoneModeText?.let { "mode $it" }) }
        item {
            BandCard(if (st.pressureState == "ok") b.green else Palette.Red, Icons.Outlined.Speed, "Pression", "${Fmt.num(s?.pressure)} bar",
                when (st.pressureState) { "low" -> "trop basse"; "high" -> "trop haute"; else -> "normale" })
        }
    }
}

@Composable
private fun NotConfigured(isSuper: Boolean, configure: () -> Unit) {
    Section("Compte Ariston non configuré", icon = Icons.Outlined.Link) {
        if (isSuper) {
            Text("Le serveur n'est relié à aucun compte Ariston NET. Configure-le pour piloter la pompe à chaleur.")
            Button(configure) { Text("Configurer le compte Ariston") }
        } else Text("Le super admin doit d'abord relier le serveur au compte Ariston NET.")
    }
}

@Composable
fun OutdatedCard() {
    Section("Serveur à mettre à jour", icon = Icons.Outlined.SystemUpdate) {
        Text("Ton serveur Ma PAC est plus ancien que la version 1.2.0 requise par cette appli. La consultation fonctionne ; " +
            "la modification des scénarios et des offres, et le marche/arrêt chauffage et eau chaude sont désactivés tant qu'il n'est pas mis à jour.",
            style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun Warnings(st: Status) {
    val items = buildList {
        st.rateLimit.blockedUntil?.let { add("Ariston limite les requêtes jusqu'à ${Fmt.dateTime(it)}.") }
        st.overlaps.forEach { add(it.text) }
    }
    if (items.isNotEmpty()) Section("À vérifier", icon = Icons.Outlined.Warning) {
        items.forEach { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
    }
}

@Composable
private fun RoundStep(label: String, desc: String, onClick: () -> Unit) {
    FilledTonalIconButton(onClick, Modifier.size(52.dp).semantics { contentDescription = desc }, shape = CircleShape) { Text(label, style = MaterialTheme.typography.headlineSmall) }
}

/** Heure « 22 h 00 », précédée de « demain » si ce n'est pas aujourd'hui. */
private fun whenLabel(epoch: Double): String {
    val z = java.time.ZoneId.systemDefault()
    val d = java.time.Instant.ofEpochMilli((epoch * 1000).toLong()).atZone(z)
    val today = java.time.LocalDate.now(z)
    val prefix = when (d.toLocalDate()) { today -> ""; today.plusDays(1) -> "demain "; else -> d.format(java.time.format.DateTimeFormatter.ofPattern("EEE d/MM", java.util.Locale.FRANCE)) + " " }
    return prefix + Fmt.hourLabel(epoch)
}

@Composable
private fun ManualChoice(selected: Boolean, enabled: Boolean, title: String, subtitle: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable(enabled = enabled, onClick = onClick).padding(vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected, onClick = { onClick() }, enabled = enabled)
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.Medium, color = if (enabled) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant)
            Text(subtitle, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun SetpointCard(st: Status, busy: Boolean, act: HomeActions) {
    val s = st.state
    val min = s?.comfortMin ?: 5.0
    val max = s?.comfortMax ?: 35.0
    val step = (s?.comfortStep ?: 0.5).coerceAtLeast(0.5)
    // 1.2.9 : consigne réellement active = ZoneDesiredTemp relu sur la PAC (manuel Ariston compris), sinon cible du programme
    val active = s?.desired ?: st.effective?.temp
    var temp by remember(active) { mutableStateOf(active ?: 19.0) }
    val nowTs = System.currentTimeMillis() / 1000.0
    // 1.2.9 : un « prochain changement » déjà passé (état périmé) n'est pas proposé
    val nextChange = (st.nextChangeAt ?: st.effective?.takeIf { it.source == "scenario" }?.nextAt)?.takeIf { it > nowTs }
    var choice by remember { mutableStateOf(if (nextChange != null) 0 else 2) }
    val nowZ = java.time.ZonedDateTime.now()
    var pickH by remember { mutableIntStateOf((nowZ.hour + 2) % 24) }
    var pickM by remember { mutableIntStateOf(0) }
    var showPicker by remember { mutableStateOf(false) }
    fun pickedEpoch(): Double {
        val z = java.time.ZoneId.systemDefault()
        val now = java.time.ZonedDateTime.now(z)
        var t = now.withHour(pickH).withMinute(pickM).withSecond(0).withNano(0)
        if (!t.isAfter(now)) t = t.plusDays(1)
        return t.toEpochSecond().toDouble()
    }
    val oldServer = act.timedManualSupported == false
    MCard {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            IconBadge(Icons.Outlined.Thermostat)
            Column(Modifier.weight(1f)) {
                Text("Passage en manuel", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                val eff = st.effective
                val ext = active != null && eff?.temp != null && kotlin.math.abs(active - eff.temp) > 0.05
                val src = when {
                    eff?.source == "eteint" -> "chauffage arrêté"
                    st.override != null -> "manuelle"
                    s?.zoneModeText == "Manuel" && ext -> "manuelle (appli Ariston)"
                    eff?.source == "scenario" -> "programme"
                    eff?.source == "manuel" -> "manuelle"
                    s?.zoneModeText == "Manuel" -> "manuelle"
                    else -> "aucun programme"
                }
                Text("Consigne ${Fmt.temp(active)} · $src" +
                    if (ext && eff?.source == "scenario") " · programme ${Fmt.temp(eff.temp)}" else "", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (st.override != null) Pill("Manuel")
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceEvenly) {
            RoundStep("−", "Baisser") { temp = (temp - step).coerceAtLeast(min) }
            Text(Fmt.temp(temp), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold, color = tempColor(temp))
            RoundStep("+", "Monter") { temp = (temp + step).coerceAtMost(max) }
        }
        if (nextChange != null) ManualChoice(choice == 0, true, "Jusqu'au prochain changement (${whenLabel(nextChange)})", "puis retour au programme") { choice = 0 }
        ManualChoice(choice == 1, !oldServer, "Jusqu'à… " + if (choice == 1) whenLabel(pickedEpoch()) else "",
            if (oldServer) "nécessite le serveur 1.2.4" else "puis retour au programme") { choice = 1; showPicker = true }
        ManualChoice(choice == 2, true, "Jusqu'à nouvel ordre", "le programme reste en pause") { choice = 2 }
        Button({
            when (choice) {
                0 -> if (nextChange != null) act.manual(temp, true) else act.manualUntil(temp, "resume")
                1 -> act.manualUntil(temp, pickedEpoch().toLong().toString())
                else -> act.manual(temp, false)
            }
        }, enabled = !busy, modifier = Modifier.fillMaxWidth().height(48.dp)) { Text("Appliquer") }
        st.override?.let { o ->
            Text(if (o.until != null) "${Fmt.temp(o.temp)} jusqu'à ${whenLabel(o.until)}" else "${Fmt.temp(o.temp)} · programme en pause",
                style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
            OutlinedButton(act.resume, Modifier.fillMaxWidth()) { Text("Reprendre le programme") }
        }
    }
    if (showPicker) {
        val tps = rememberTimePickerState(initialHour = pickH, initialMinute = pickM, is24Hour = true)
        AlertDialog(onDismissRequest = { showPicker = false }, confirmButton = {
            TextButton({ pickH = tps.hour; pickM = tps.minute; showPicker = false }) { Text("OK") }
        }, dismissButton = { TextButton({ showPicker = false }) { Text("Annuler") } },
            title = { Text("Jusqu'à quelle heure ?") }, text = { TimePicker(tps) })
    }
}

@Composable
private fun PowerRow(icon: ImageVector, title: String, state: String, checked: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        IconBadge(icon, tint = if (checked) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant)
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Dot(if (checked) LocalBrand.current.green else MaterialTheme.colorScheme.outline)
                Text(state, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Switch(checked, onChange, enabled = enabled)
    }
}

@Composable
private fun HeatingCard(st: Status, act: HomeActions) {
    val p = st.power
    var confirm by remember { mutableStateOf<Boolean?>(null) }
    MCard {
        val canToggle = p.supports(!p.heating, p.dhw)
        PowerRow(Icons.Outlined.LocalFireDepartment, "Chauffage", if (p.heating) "En marche" else "Arrêté", p.heating, canToggle) { confirm = it }
        if (!canToggle) Text("Ton installation ne propose pas ${if (p.heating) "l'arrêt du chauffage seul" else "ce mode"}.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    confirm?.let { on ->
        Confirm(if (on) "Rallumer le chauffage ? Les scénarios reprennent." else "Arrêter le chauffage ? L'eau chaude n'est pas modifiée ; les scénarios sont suspendus.",
            { confirm = null }) { act.power(on, null) }
    }
}

@Composable
private fun DhwCard(st: Status, act: HomeActions) {
    val p = st.power
    val s = st.state
    var confirm by remember { mutableStateOf<Boolean?>(null) }
    MCard {
        val canToggle = p.supports(p.heating, !p.dhw)
        PowerRow(Icons.Outlined.WaterDrop, "Eau chaude", if (p.dhw) "En marche" else "Arrêtée", p.dhw, canToggle) { confirm = it }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            s?.dhwStorage?.let { Pill("Ballon ${Fmt.temp(it)}", LocalBrand.current.green, androidx.compose.ui.graphics.Color.White) }
            s?.dhw?.let { Pill("Consigne ${Fmt.temp(it)}") }
        }
        if (!canToggle) Text("Ton installation ne propose pas ${if (p.dhw) "l'arrêt de l'eau chaude seule" else "ce mode"}.",
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        p.plantModeText?.let { Text("Mode Ariston : $it", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
    confirm?.let { on ->
        Confirm(if (on) "Rallumer l'eau chaude ?" else "Arrêter l'eau chaude ? Le chauffage n'est pas modifié.", { confirm = null }) { act.power(null, on) }
    }
}

@Composable
private fun PressureCard(st: Status, isAdmin: Boolean, act: HomeActions) {
    val p = st.state?.pressure
    val set = st.settings
    var edit by remember { mutableStateOf(false) }
    MCard {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            IconBadge(Icons.Outlined.Speed)
            Column(Modifier.weight(1f)) {
                Text("Pression du circuit", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text("Alerte sous ${Fmt.num(set.pressureMin)} ou au-dessus de ${Fmt.num(set.pressureMax)} bar · toutes les ${set.pressureIntervalMin} min",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val alert = st.pressureState != "ok"
            Text("${Fmt.num(p)} bar", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold,
                color = if (alert) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
        }
        if (isAdmin) TextButton({ edit = true }) { Text("Modifier les seuils") }
    }
    if (edit) {
        var lo by remember { mutableStateOf(Fmt.num(set.pressureMin)) }
        var hi by remember { mutableStateOf(Fmt.num(set.pressureMax)) }
        var iv by remember { mutableStateOf(set.pressureIntervalMin.toString()) }
        var err by remember { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { edit = false }, title = { Text("Seuils de pression") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Field("Minimum (bar)", lo, { lo = it }, number = true)
                    Field("Maximum (bar)", hi, { hi = it }, number = true)
                    Field("Intervalle de relevé (min, ≥ 5)", iv, { iv = it }, number = true)
                    if (err) Text("Valeurs invalides.", color = MaterialTheme.colorScheme.error)
                }
            },
            confirmButton = {
                TextButton({
                    val a = Fmt.parseNum(lo); val b = Fmt.parseNum(hi); val c = iv.trim().toIntOrNull()
                    if (a == null || b == null || c == null) err = true else { edit = false; act.thresholds(a, b, c) }
                }) { Text("Enregistrer") }
            },
            dismissButton = { TextButton({ edit = false }) { Text("Annuler") } })
    }
}

/** Bouton rond violet « + ». */
@Composable
fun AddFab(desc: String, modifier: Modifier = Modifier, onClick: () -> Unit) {
    FloatingActionButton(onClick, modifier.padding(20.dp), shape = CircleShape, containerColor = Palette.Violet, contentColor = androidx.compose.ui.graphics.Color.White) {
        Icon(androidx.compose.material.icons.Icons.Filled.Add, desc)
    }
}

@Composable
fun BackHeader(title: String, subtitle: String? = null, onBack: () -> Unit) {
    val b = LocalBrand.current
    Header(title, subtitle, leading = {
        IconButton(onBack, Modifier.padding(top = 12.dp, end = 4.dp).clip(CircleShape).background(b.onHeader.copy(alpha = 0.15f))) {
            Icon(androidx.compose.material.icons.Icons.AutoMirrored.Filled.ArrowBack, "Retour", tint = b.onHeader)
        }
    })
}
