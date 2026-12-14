@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package fr.mapac.app.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import fr.mapac.app.net.Plage
import fr.mapac.app.net.Scenario
import fr.mapac.app.net.ScenariosResp
import kotlinx.coroutines.launch

@Composable
fun ScenariosTab(vm: AppVm) {
    var data by remember { mutableStateOf<ScenariosResp?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    var editing by remember { mutableStateOf<Scenario?>(null) }
    var deleting by remember { mutableStateOf<Scenario?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(reload) { vm.call { scenarios() }?.let { data = it } }
    fun act(ok: String?, block: suspend fr.mapac.app.net.ApiClient.() -> Unit) = scope.launch {
        if (vm.call(block) != null) { ok?.let { vm.message = it }; reload++; vm.refreshStatus() }
    }
    val e = editing
    if (e != null) {
        BackHandler { editing = null }
        ScenarioEditor(e, onBack = { editing = null }) { s ->
            scope.launch { if (vm.call { saveScenario(s) } != null) { editing = null; vm.message = "Scénario enregistré."; reload++; vm.refreshStatus() } }
        }
        return
    }
    ScenariosContent(data, outdated = vm.outdated, onNew = { editing = Scenario(name = "") }, onEdit = { editing = it },
        onDuplicate = { act("Copie créée (désactivée).") { duplicateScenario(it.id) } },
        onToggle = { s, on -> act(null) { saveScenario(s.copy(enabled = on)) } },
        onDelete = { deleting = it })
    deleting?.let { s -> Confirm("Supprimer le scénario « ${s.name} » ?", { deleting = null }) { act("Scénario supprimé.") { deleteScenario(s.id) } } }
}

@Composable
fun ScenariosContent(data: ScenariosResp?, outdated: Boolean = false, onNew: () -> Unit, onEdit: (Scenario) -> Unit, onDuplicate: (Scenario) -> Unit,
                     onToggle: (Scenario, Boolean) -> Unit, onDelete: (Scenario) -> Unit) {
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
            val active = data?.scenarios?.filter { it.enabled }.orEmpty()
            Header("Scénarios", "${active.size} actif${if (active.size > 1) "s" else ""} · hors plages : ${Fmt.temp(data?.defaultTemp)}")
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                if (outdated) OutdatedCard()
                MCard {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        IconBadge(Icons.Outlined.CalendarMonth)
                        Column(Modifier.weight(1f)) {
                            Text("Ma semaine", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                            Text("Scénarios actifs réunis", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    WeekTimeline({ d -> active.flatMap { it.day(d) } })
                    TempLegend(active.flatMap { sc -> (1..7).flatMap { d -> sc.day(d) } }.map { it.temp } + listOfNotNull(data?.defaultTemp))
                }
                data?.overlaps?.takeIf { it.isNotEmpty() }?.let { ov ->
                    Section("Chevauchements", icon = Icons.Outlined.Warning) {
                        ov.forEach { Text(it.text, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
                        Text("En cas de chevauchement, la plage qui commence le plus tard l'emporte.", style = MaterialTheme.typography.labelSmall)
                    }
                }
                if (data != null && data.scenarios.isEmpty()) MCard {
                    Text("Aucun scénario", style = MaterialTheme.typography.titleMedium)
                    Text("Touche « + » pour créer ta première semaine de chauffage.", style = MaterialTheme.typography.bodyMedium)
                }
                if (!outdated) data?.scenarios?.forEach { s -> ScenarioCard(s, onEdit, onDuplicate, onToggle, onDelete) }
                VSpace(72.dp)
            }
        }
        if (!outdated) AddFab("Nouveau scénario", Modifier.align(Alignment.BottomEnd), onNew)
    }
}

@Composable
private fun ScenarioCard(s: Scenario, onEdit: (Scenario) -> Unit, onDuplicate: (Scenario) -> Unit,
                         onToggle: (Scenario, Boolean) -> Unit, onDelete: (Scenario) -> Unit) {
    MCard(onClick = { onEdit(s) }) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(s.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    if (s.enabled) Pill("Actif")
                }
                Text(Fmt.days(s.activeDays).replaceFirstChar { it.uppercase() } + " · ${s.activeDays.sumOf { s.day(it).size }} plages",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(s.enabled, { onToggle(s, it) })
        }
        WeekTimeline({ s.day(it) })
        TempLegend((1..7).flatMap { d -> s.day(d) }.map { it.temp })
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            TextButton({ onEdit(s) }) { Icon(Icons.Outlined.Edit, null, Modifier.size(18.dp)); Text(" Modifier") }
            TextButton({ onDuplicate(s) }) { Icon(Icons.Outlined.ContentCopy, null, Modifier.size(18.dp)); Text(" Dupliquer") }
            Spacer(Modifier.weight(1f))
            IconButton({ onDelete(s) }) { Icon(Icons.Outlined.Delete, "Supprimer", tint = MaterialTheme.colorScheme.error) }
        }
    }
}

class PlageForm(start: String, end: String, temp: Double) {
    var start by mutableStateOf(start); var end by mutableStateOf(end); var temp by mutableDoubleStateOf(temp)
    fun parsed(): Plage? {
        val a = Fmt.parseHhmm(start) ?: return null
        val b = Fmt.parseHhmm(end) ?: return null
        return if (a == b) null else Plage(a, b, temp)
    }
}

/** Éditeur plein écran : chaque jour a ses propres plages. */
@Composable
fun ScenarioEditor(initial: Scenario, startDay: Int = 1, onBack: () -> Unit, onSave: (Scenario) -> Unit) {
    var name by remember { mutableStateOf(initial.name) }
    var enabled by remember { mutableStateOf(initial.enabled) }
    val week: Map<Int, SnapshotStateList<PlageForm>> = remember {
        (1..7).associateWith { d -> mutableStateListOf<PlageForm>().apply { initial.day(d).forEach { add(PlageForm(Fmt.hhmm(it.start), Fmt.hhmm(it.end), it.temp)) } } }
    }
    var day by remember { mutableIntStateOf(startDay) }
    var copying by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding()) {
        BackHeader(if (initial.id == 0) "Nouveau scénario" else "Modifier le scénario", name.ifBlank { null }, onBack)
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            MCard {
                Field("Nom du scénario", name, { name = it })
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Scénario actif", Modifier.weight(1f)); Switch(enabled, { enabled = it })
                }
            }
            MCard {
                Text("Jour à régler", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (d in 1..7) DayChip(Fmt.DAY_SHORT[d - 1], d == day, Fmt.DAY_NAMES[d - 1], dot = week.getValue(d).isNotEmpty()) { day = d }
                }
                Text(Fmt.DAY_NAMES[day - 1].replaceFirstChar { it.uppercase() }, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
                val list = week.getValue(day)
                if (list.isEmpty()) Text("Aucune plage : température hors plages toute la journée.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                list.forEachIndexed { i, p -> PlageRow(i + 1, p) { list.removeAt(i) } }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton({ list.add(PlageForm(list.lastOrNull()?.end ?: "06:30", "", list.lastOrNull()?.temp ?: 19.0)) }) {
                        Icon(Icons.Outlined.AddCircleOutline, null, Modifier.size(18.dp)); Text(" Ajouter une plage")
                    }
                    OutlinedButton({ copying = true }, enabled = list.isNotEmpty()) {
                        Icon(Icons.Outlined.ContentCopy, null, Modifier.size(18.dp)); Text(" Copier ce jour vers…")
                    }
                }
                Text("Fin avant le début = la plage passe minuit.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            MCard {
                Text("Aperçu de la semaine", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                WeekTimeline({ d -> week.getValue(d).mapNotNull { it.parsed() } }, highlight = day, onDay = { day = it })
                TempLegend(week.values.flatten().mapNotNull { it.parsed()?.temp })
            }
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button({
                val bad = (1..7).firstOrNull { d -> week.getValue(d).any { it.parsed() == null } }
                error = when {
                    name.isBlank() -> "Donne un nom au scénario."
                    bad != null -> "${Fmt.DAY_NAMES[bad - 1].replaceFirstChar { it.uppercase() }} : heures au format HH:MM, début différent de la fin."
                    (1..7).all { week.getValue(it).isEmpty() } -> "Ajoute au moins une plage."
                    else -> null
                }
                if (error == null) onSave(initial.copy(name = name.trim(), enabled = enabled, days = emptyList(),
                    schedule = (1..7).associate { d -> d.toString() to week.getValue(d).mapNotNull { it.parsed() }.sortedBy { it.start } }))
            }, Modifier.fillMaxWidth().height(52.dp)) { Text("Enregistrer") }
            VSpace(24.dp)
        }
    }
    if (copying) {
        var targets by remember { mutableStateOf(emptySet<Int>()) }
        AlertDialog(onDismissRequest = { copying = false }, title = { Text("Copier ${Fmt.DAY_NAMES[day - 1]} vers…") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    DaysPicker(targets, { targets = it - day })
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AssistChip({ targets = (1..5).toSet() - day }, { Text("Semaine") })
                        AssistChip({ targets = setOf(6, 7) - day }, { Text("Week-end") })
                        AssistChip({ targets = (1..7).toSet() - day }, { Text("Tous") })
                    }
                    Text("Les plages des jours choisis seront remplacées.", style = MaterialTheme.typography.bodySmall)
                }
            },
            confirmButton = {
                TextButton({
                    val src = week.getValue(day).map { Triple(it.start, it.end, it.temp) }
                    targets.forEach { d -> week.getValue(d).apply { clear(); src.forEach { (a, b, t) -> add(PlageForm(a, b, t)) } } }
                    copying = false
                }, enabled = targets.isNotEmpty()) { Text("Copier") }
            },
            dismissButton = { TextButton({ copying = false }) { Text("Annuler") } })
    }
}

@Composable
private fun PlageRow(n: Int, p: PlageForm, onDelete: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ColorSwatch(tempColor(p.temp))
            Text("Plage $n", style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
            IconButton(onDelete, Modifier.size(32.dp)) { Icon(Icons.Outlined.Delete, "Supprimer la plage $n", tint = MaterialTheme.colorScheme.error) }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Field("Début", p.start, { p.start = it }, Modifier.weight(1f))
            Field("Fin", p.end, { p.end = it }, Modifier.weight(1f))
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Température", Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            FilledTonalIconButton({ p.temp = (p.temp - 0.5).coerceAtLeast(5.0) }, shape = CircleShape) { Text("−") }
            Text(Fmt.temp(p.temp), fontWeight = FontWeight.Bold, color = tempColor(p.temp))
            FilledTonalIconButton({ p.temp = (p.temp + 0.5).coerceAtMost(35.0) }, shape = CircleShape) { Text("+") }
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
    }
}
