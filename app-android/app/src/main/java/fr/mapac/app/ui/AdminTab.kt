@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package fr.mapac.app.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import fr.mapac.app.net.AristonStatus
import fr.mapac.app.net.Category
import fr.mapac.app.net.Cats
import fr.mapac.app.net.Device
import fr.mapac.app.net.TPlage
import fr.mapac.app.net.Tariff
import fr.mapac.app.net.TariffsResp
import fr.mapac.app.net.UserDto
import kotlinx.coroutines.launch

@Composable
fun AdminTab(vm: AppVm) {
    val sup = vm.user?.isSuper == true
    val page = vm.adminPage
    if (page != null) BackHandler { vm.adminPage = null }
    when (page) {
        "ariston" -> AdminPage("Compte Ariston", vm) { AristonSection(vm) }
        "users" -> AdminPage("Utilisateurs", vm) { UsersSection(vm) }
        "devices" -> AdminPage("Appareils", vm) { DevicesSection(vm) }
        "tariffs" -> TariffsPage(vm)
        else -> AdminMenu(vm.user?.username.orEmpty(), sup) { vm.adminPage = it }
    }
}

@Composable
fun AdminMenu(username: String, sup: Boolean, open: (String) -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        Header("Réglages", "Connecté en tant que $username")
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            MCard(pad = 10.dp) {
                if (sup) ListRow(Icons.Outlined.Link, "Compte Ariston", "Identifiants, installation, test") { open("ariston") }
                ListRow(Icons.Outlined.People, "Utilisateurs", "Comptes et rôles") { open("users") }
                if (sup) ListRow(Icons.Outlined.PhoneAndroid, "Appareils", "Téléphones appairés") { open("devices") }
                ListRow(Icons.Outlined.Euro, "Offre d'électricité", "Heures pleines, creuses et vertes", dot = true) { open("tariffs") }
            }
        }
    }
}

@Composable
private fun AdminPage(title: String, vm: AppVm, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        BackHeader(title, "Réglages", { vm.adminPage = null })
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp), content = content)
    }
}

@Composable
private fun AristonSection(vm: AppVm) {
    var st by remember { mutableStateOf<AristonStatus?>(null) }
    var usr by remember { mutableStateOf("") }
    var pwd by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { st = vm.call { aristonStatus() } }
    val s = st
    Section("Compte Ariston NET") {
        if (s?.configured == true) {
            Text("Compte configuré (identifiants stockés chiffrés sur le serveur, jamais renvoyés).")
            s.installation?.let { Text("Installation : ${it.name ?: it.gw} · zones : ${it.zones.joinToString { z -> z.name.ifBlank { "Zone ${z.num}" } }}") }
            s.message?.let { Text("Dernier test : $it", color = if (s.lastTestOk == false) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface) }
            if (s.plants.size > 1) {
                Text("Choisir l'installation :")
                s.plants.forEach { p -> TextButton({ scope.launch { vm.call { selectInstallation(p.gw) }; st = vm.call { aristonStatus() } } }) { Text(p.name ?: p.gw) } }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton({ scope.launch { vm.call { testAriston() }?.let { st = it } } }) { Text("Tester") }
                OutlinedButton({ confirm = true }) { Text("Déconnecter") }
            }
            Text("Remplacer les identifiants :", style = MaterialTheme.typography.labelLarge)
        } else {
            Text("Aucun compte configuré. Saisis l'identifiant et le mot de passe de l'appli Ariston NET : ils sont envoyés au serveur, " +
                    "qui les stocke chiffrés et ne les renvoie jamais.")
        }
        Field("Identifiant Ariston (e-mail)", usr, { usr = it })
        Field("Mot de passe Ariston", pwd, { pwd = it }, password = true)
        Button({
            scope.launch {
                vm.call { setAriston(usr.trim(), pwd) }?.let { st = it; pwd = ""; vm.message = "Compte Ariston relié."; vm.refreshStatus() }
            }
        }, enabled = usr.isNotBlank() && pwd.isNotEmpty() && !vm.busy) { Text("Enregistrer et tester") }
    }
    if (confirm) Confirm("Déconnecter le compte Ariston ? Le pilotage s'arrête jusqu'à une nouvelle configuration.", { confirm = false }) {
        scope.launch { vm.call { disconnectAriston() }?.let { st = it; vm.refreshStatus() } }
    }
}

@Composable
private fun UsersSection(vm: AppVm) {
    var users by remember { mutableStateOf<List<UserDto>>(emptyList()) }
    var reload by remember { mutableStateOf(0) }
    var create by remember { mutableStateOf(false) }
    var resetFor by remember { mutableStateOf<UserDto?>(null) }
    var deleteFor by remember { mutableStateOf<UserDto?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) { vm.call { users() }?.let { users = it } }
    Button({ create = true }) { Icon(Icons.Default.Add, null); Text(" Nouveau compte") }
    users.forEach { u ->
        Section("${u.username} · ${Fmt.role(u.role)}") {
            if (u.disabled) Text("Désactivé", color = MaterialTheme.colorScheme.error)
            if (u.mustChange) Text("Mot de passe à changer à la prochaine connexion")
            val manageable = u.id != vm.user?.id && u.role != "superadmin" && (vm.user?.isSuper == true || u.role == "user")
            if (manageable) Row {
                TextButton({ scope.launch { if (vm.call { updateUser(u.id, disabled = !u.disabled) } != null) reload++ } }) {
                    Text(if (u.disabled) "Réactiver" else "Désactiver")
                }
                TextButton({ resetFor = u }) { Text("Mot de passe") }
                TextButton({ deleteFor = u }) { Text("Supprimer") }
            }
        }
    }
    if (create) {
        var name by remember { mutableStateOf("") }
        var pw by remember { mutableStateOf("") }
        var role by remember { mutableStateOf("user") }
        AlertDialog(onDismissRequest = { create = false }, title = { Text("Nouveau compte") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Field("Identifiant", name, { name = it })
                    Field("Mot de passe initial (à changer à la 1re connexion)", pw, { pw = it }, password = true)
                    if (vm.user?.isSuper == true) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(role == "user", { role = "user" }, label = { Text("Utilisateur") })
                        FilterChip(role == "admin", { role = "admin" }, label = { Text("Admin") })
                    }
                }
            },
            confirmButton = { TextButton({ scope.launch { if (vm.call { createUser(name.trim(), pw, role) } != null) { create = false; reload++; vm.message = "Compte créé." } } }) { Text("Créer") } },
            dismissButton = { TextButton({ create = false }) { Text("Annuler") } })
    }
    resetFor?.let { u ->
        var pw by remember { mutableStateOf("") }
        AlertDialog(onDismissRequest = { resetFor = null }, title = { Text("Nouveau mot de passe pour ${u.username}") },
            text = { Field("Mot de passe provisoire", pw, { pw = it }, password = true) },
            confirmButton = { TextButton({ scope.launch { if (vm.call { updateUser(u.id, password = pw) } != null) { resetFor = null; reload++; vm.message = "Mot de passe réinitialisé." } } }) { Text("Enregistrer") } },
            dismissButton = { TextButton({ resetFor = null }) { Text("Annuler") } })
    }
    deleteFor?.let { u -> Confirm("Supprimer le compte ${u.username} ?", { deleteFor = null }) { scope.launch { if (vm.call { deleteUser(u.id) } != null) reload++ } } }
}

@Composable
private fun DevicesSection(vm: AppVm) {
    var devices by remember { mutableStateOf<List<Device>>(emptyList()) }
    var reload by remember { mutableStateOf(0) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) { vm.call { devices() }?.let { devices = it } }
    Text("Pour révoquer tous les appareils d'un coup : « sudo mapac-admin rotate-pairing-token » sur le serveur.",
        style = MaterialTheme.typography.labelSmall)
    devices.forEach { d ->
        Section(d.name + if (d.current) " (cet appareil)" else "") {
            Text("Appairé le ${Fmt.dateTime(d.createdAt)} · vu ${Fmt.dateTime(d.lastSeen)}")
            if (d.revoked) Text("Révoqué", color = MaterialTheme.colorScheme.error)
            if (!d.current) Row {
                if (!d.revoked) TextButton({ scope.launch { if (vm.call { revokeDevice(d.id) } != null) reload++ } }) { Text("Révoquer") }
                TextButton({ scope.launch { if (vm.call { deleteDevice(d.id) } != null) reload++ } }) { Text("Supprimer") }
            }
        }
    }
}

@Composable
private fun TariffsPage(vm: AppVm) {
    var data by remember { mutableStateOf<TariffsResp?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    var editing by remember { mutableStateOf<Tariff?>(null) }
    var deleting by remember { mutableStateOf<Tariff?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) { data = vm.call { tariffs() } }
    val e = editing
    if (e != null) {
        BackHandler { editing = null }
        TariffEditor(e, { editing = null }) { nt -> scope.launch { if (vm.call { saveTariff(nt) } != null) { editing = null; reload++; vm.message = "Offre enregistrée." } } }
        return
    }
    TariffsContent(data, vm.outdated, { vm.adminPage = null }, { editing = Tariff(name = "", effectiveFrom = java.time.LocalDate.now().toString()) }, { editing = it }, { deleting = it })
    deleting?.let { t -> Confirm("Supprimer l'offre « ${t.name} » du ${t.effectiveFrom} ?", { deleting = null }) {
        scope.launch { if (vm.call { deleteTariff(t.id) } != null) reload++ } } }
}

@Composable
fun TariffsContent(data: TariffsResp?, outdated: Boolean, onBack: () -> Unit, onNew: () -> Unit, onEdit: (Tariff) -> Unit, onDelete: (Tariff) -> Unit) {
    val b = LocalBrand.current
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
            BackHeader("Offre d'électricité", "Prix et horaires de ton contrat", onBack)
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                MCard {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Dot(); Text("Recopie ton contrat : rien n'est prérempli. Pour un changement de prix, ajoute une nouvelle version avec sa date d'effet ; l'historique garde les anciens prix.",
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
                if (outdated) OutdatedCard()
                if (data != null && !data.configured) Text("Tarif non configuré.", color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(horizontal = 8.dp))
                if (!outdated) data?.tariffs?.forEach { t ->
                    MCard(onClick = { onEdit(t) }) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Column(Modifier.weight(1f)) {
                                Text(t.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                                Text("À partir du ${t.effectiveFrom}" + (t.subscription?.let { " · abonnement ${Fmt.eur(it)}/mois" } ?: ""),
                                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            if (t.id == data.currentId) Pill("En vigueur")
                        }
                        if (t.needsReview) Pill("Converti de l'ancien format : à vérifier", MaterialTheme.colorScheme.errorContainer, MaterialTheme.colorScheme.onErrorContainer)
                        Cats.KEYS.filter { it in t.categories }.forEach { k ->
                            val c = t.categories.getValue(k)
                            Row(verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Box(Modifier.padding(top = 4.dp)) { ColorSwatch(b.category(k)) }
                                Column(Modifier.weight(1f)) {
                                    Text(Cats.LABEL.getValue(k), style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                                    Text(if (c.plages.isEmpty()) "le reste du temps" else c.plages.joinToString(" · ") { "${Fmt.days(it.days)} ${it.start}–${it.end}" },
                                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                Text("${Fmt.num(c.price, 4)} €", fontWeight = FontWeight.SemiBold)
                            }
                        }
                        WeekCategories({ k -> t.categories[k]?.let { it.plages to true } })
                        Row {
                            TextButton({ onEdit(t) }) { Icon(Icons.Outlined.Edit, null, Modifier.size(18.dp)); Text(" Modifier") }
                            Spacer(Modifier.weight(1f))
                            IconButton({ onDelete(t) }) { Icon(Icons.Outlined.Delete, "Supprimer", tint = MaterialTheme.colorScheme.error) }
                        }
                    }
                }
                VSpace(72.dp)
            }
        }
        if (!outdated) AddFab("Nouvelle offre", Modifier.align(Alignment.BottomEnd), onNew)
    }
}

/** Semaine colorée par catégorie : heures pleines sans plage = fond. */
@Composable
fun WeekCategories(cat: (String) -> Pair<List<TPlage>, Boolean>?) {
    val b = LocalBrand.current
    val track = MaterialTheme.colorScheme.surfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        for (d in 1..7) Row(verticalAlignment = Alignment.CenterVertically) {
            Text(Fmt.DAY_SHORT[d - 1], Modifier.width(34.dp), style = MaterialTheme.typography.labelSmall)
            androidx.compose.foundation.Canvas(Modifier.weight(1f).height(10.dp)) {
                val r = CornerRadius(size.height / 2)
                val full = cat("pleines")?.takeIf { it.second && it.first.isEmpty() } != null
                drawRoundRect(if (full) b.category("pleines") else track, cornerRadius = r)
                fun seg(a: Int, e: Int, c: Color) = drawRoundRect(c, Offset(size.width * a / 1440f, 0f), Size(size.width * (e - a) / 1440f, size.height), r)
                for (k in Cats.KEYS) {
                    val (plages, on) = cat(k) ?: continue
                    if (!on) continue
                    val c = b.category(k)
                    for (p in plages) {
                        val s = Fmt.parseHhmm(p.start) ?: continue
                        val e = Fmt.parseHhmm(p.end) ?: continue
                        val wraps = e <= s
                        if (d in p.days) seg(s, if (wraps) 1440 else e, c)
                        if (wraps && e > 0 && ((d + 5) % 7 + 1) in p.days) seg(0, e, c)
                    }
                }
            }
        }
    }
}

private class TPlageForm(days: Set<Int>, start: String, end: String) {
    var days by mutableStateOf(days); var start by mutableStateOf(start); var end by mutableStateOf(end)
    fun toPlage() = TPlage(days.sorted(), Fmt.parseHhmm(start)?.let(Fmt::hhmm) ?: "", Fmt.parseHhmm(end)?.let(Fmt::hhmm) ?: "")
}

private class CatForm(on: Boolean, price: String, plages: List<TPlageForm>) {
    var on by mutableStateOf(on); var price by mutableStateOf(price)
    val plages: SnapshotStateList<TPlageForm> = mutableStateListOf<TPlageForm>().apply { addAll(plages) }
}

/** Éditeur plein écran d'une offre : nom libre, 3 catégories avec prix et plages (jours par plage). */
@Composable
fun TariffEditor(initial: Tariff, onBack: () -> Unit, onSave: (Tariff) -> Unit) {
    val b = LocalBrand.current
    var name by remember { mutableStateOf(initial.name) }
    var from by remember { mutableStateOf(initial.effectiveFrom) }
    var sub by remember { mutableStateOf(initial.subscription?.let { Fmt.num(it, 2) } ?: "") }
    val forms = remember {
        Cats.KEYS.associateWith { k ->
            val c = initial.categories[k]
            CatForm(c != null || (initial.id == 0 && k != "vertes"), c?.let { Fmt.num(it.price, 4) } ?: "",
                c?.plages?.map { TPlageForm(it.days.toSet(), it.start, it.end) } ?: emptyList())
        }
    }
    var error by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding()) {
        BackHeader(if (initial.id == 0) "Nouvelle offre" else "Modifier l'offre", name.ifBlank { null }, onBack)
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            MCard {
                Field("Nom de l'offre (ex. Happy heure verte)", name, { name = it })
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Field("Date d'effet", from, { from = it }, Modifier.weight(1f))
                    Field("Abo. €/mois", sub, { sub = it }, Modifier.weight(1f), number = true)
                }
            }
            for (k in Cats.KEYS) {
                val f = forms.getValue(k)
                MCard(pad = 0.dp) {
                    Box(Modifier.fillMaxWidth().height(8.dp).background(b.category(k)))
                    Column(Modifier.padding(start = 18.dp, end = 18.dp, bottom = 18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(Cats.LABEL.getValue(k), Modifier.weight(1f), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                            Switch(f.on, { f.on = it })
                        }
                        if (f.on) {
                            Field("Prix €/kWh", f.price, { f.price = it }, number = true)
                            if (k == "pleines") Text("Sans plage : toutes les heures non couvertes par les heures creuses et vertes.",
                                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            f.plages.forEachIndexed { i, p ->
                                Column(Modifier.clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f)).padding(10.dp),
                                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text("Plage ${i + 1}", Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                                        IconButton({ f.plages.removeAt(i) }, Modifier.size(32.dp)) { Icon(Icons.Outlined.Delete, "Supprimer la plage", tint = MaterialTheme.colorScheme.error) }
                                    }
                                    DaysPicker(p.days, { p.days = it })
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        Field("Début", p.start, { p.start = it }, Modifier.weight(1f))
                                        Field("Fin", p.end, { p.end = it }, Modifier.weight(1f))
                                    }
                                }
                            }
                            OutlinedButton({ f.plages.add(TPlageForm((1..7).toSet(), "", "")) }) {
                                Icon(Icons.Filled.Add, null, Modifier.size(18.dp)); Text(" Ajouter une plage")
                            }
                        }
                    }
                }
            }
            MCard {
                Text("Aperçu de la semaine", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                WeekCategories({ k -> forms.getValue(k).let { f -> f.plages.map { it.toPlage() } to f.on } })
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Cats.KEYS.forEach { k -> Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        ColorSwatch(b.category(k)); Text(Cats.LABEL.getValue(k), style = MaterialTheme.typography.labelSmall) } }
                }
                Text("Fin avant le début = la plage passe minuit ; 00:00–00:00 = journée entière. Les plages ne doivent pas se chevaucher " +
                    "et toute la semaine doit être couverte.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button({
                val on = Cats.KEYS.filter { forms.getValue(it).on }
                error = when {
                    name.isBlank() -> "Donne un nom à l'offre."
                    !Regex("""\d{4}-\d{2}-\d{2}""").matches(from.trim()) -> "Date d'effet au format AAAA-MM-JJ (ex. 2026-11-01)."
                    sub.isNotBlank() && Fmt.parseNum(sub) == null -> "Abonnement invalide."
                    on.isEmpty() -> "Active au moins une catégorie."
                    on.any { (Fmt.parseNum(forms.getValue(it).price) ?: -1.0) < 0 } -> "Indique le prix au kWh de chaque catégorie active."
                    on.any { it != "pleines" && forms.getValue(it).plages.isEmpty() } -> "Les heures creuses et vertes ont besoin d'au moins une plage."
                    on.any { k -> forms.getValue(k).plages.any { it.toPlage().let { p -> p.start.isEmpty() || p.end.isEmpty() } } } -> "Heures attendues au format HH:MM."
                    on.any { k -> forms.getValue(k).plages.any { it.days.isEmpty() } } -> "Chaque plage doit avoir au moins un jour."
                    else -> null
                }
                if (error == null) onSave(initial.copy(name = name.trim(), effectiveFrom = from.trim(), subscription = Fmt.parseNum(sub),
                    categories = on.associateWith { k -> forms.getValue(k).let { f -> Category(Fmt.parseNum(f.price)!!, f.plages.map { it.toPlage() }) } }))
            }, Modifier.fillMaxWidth().height(52.dp)) { Text("Enregistrer l'offre") }
            VSpace(24.dp)
        }
    }
}
