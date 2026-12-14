package fr.mapac.app.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import fr.mapac.app.net.ApiError
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import fr.mapac.app.net.CatCost
import fr.mapac.app.net.Cats
import fr.mapac.app.net.CostDay
import fr.mapac.app.net.CostMonth
import fr.mapac.app.net.CostYear
import fr.mapac.app.net.ElecDay
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

@Composable
fun ConsoTab(vm: AppVm) {
    var day by remember { mutableStateOf(LocalDate.now()) }
    var elec by remember { mutableStateOf<ElecDay?>(null) }
    var cost by remember { mutableStateOf<CostDay?>(null) }
    var month by remember { mutableStateOf<CostMonth?>(null) }
    var year by remember { mutableStateOf<CostYear?>(null) }
    var reload by remember { mutableIntStateOf(0) }
    var reading by remember { mutableStateOf(false) }
    var readMsg by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(day, reload) {
        elec = vm.call { electricity(day.toString()) }
        cost = vm.call { costDay(day.toString()) }
        month = vm.call { costMonth(day.toString().take(7)) }
        year = vm.call { costYear(day.year) }
    }
    ConsoContent(day, elec, cost, month, year, { day = day.minusDays(1) }, { if (day < LocalDate.now()) day = day.plusDays(1) },
        reading = reading, readMessage = readMsg, onRefreshNow = {
            if (!reading) scope.launch {
                reading = true; readMsg = null
                try {
                    val r = vm.api.refreshEnergy()
                    readMsg = "Relevé effectué (${r.stored} valeurs)."
                } catch (e: CancellationException) {
                    throw e
                } catch (e: ApiError) {
                    readMsg = if (e.code == 404) "Le serveur ne propose pas encore le relevé manuel : mets-le à jour en 1.2.2." else e.message
                } catch (e: Exception) {
                    readMsg = "Relevé impossible (${e.javaClass.simpleName})."
                } finally {
                    reading = false
                }
                reload++   // l'écran se recharge après le relevé (réussi ou non)
            }
        })
}

@Composable
fun ConsoContent(day: LocalDate, elec: ElecDay?, cost: CostDay?, month: CostMonth?, year: CostYear?, onPrev: () -> Unit, onNext: () -> Unit,
                       reading: Boolean = false, readMessage: String? = null, onRefreshNow: () -> Unit = {}) {
    val b = LocalBrand.current
    val configured = cost?.configured != false
    var zoom by remember { mutableStateOf(false) }
    val heat = elec?.heat == true || cost?.heat == true || month?.heat == true || year?.heat == true
    val noElec = "Électricité non fournie par la PAC"
    var scope by remember { mutableIntStateOf(0) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        Header("Consommation", "Électricité de la pompe à chaleur", extra = {
            Row(Modifier.fillMaxWidth().padding(top = 10.dp, end = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onPrev) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, "Jour précédent", tint = b.onHeader) }
                Text(DateTimeFormatter.ofPattern("EEEE d MMMM yyyy", Locale.FRANCE).format(day).replaceFirstChar { it.uppercase() },
                    Modifier.weight(1f), color = b.onHeader, style = MaterialTheme.typography.titleMedium, textAlign = TextAlign.Center)
                IconButton(onNext) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "Jour suivant", tint = b.onHeader) }
            }
        })
        VSpace(16.dp)
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            item { BandCard(b.yellow, Icons.Outlined.Bolt, if (heat) "Ce jour · chaleur produite" else "Ce jour", Fmt.kwh(elec?.totalKwh),
                if (heat) noElec else if (configured) Fmt.eur(cost?.energyEur) + " d'énergie" else null) }
            item { BandCard(b.green, Icons.Outlined.Euro, if (heat) "Ce mois · chaleur produite" else "Ce mois", if (heat) Fmt.kwh(month?.kwh) else if (configured) Fmt.eur(month?.totalEur) else "–",
                if (heat) noElec else month?.let { Fmt.kwh(it.kwh) + (it.subscriptionEur?.let { s -> " · abo. ${Fmt.eur(s)}" } ?: "") }) }
            item { BandCard(b.yellow, Icons.Outlined.CalendarMonth, "Année ${day.year}" + if (heat) " · chaleur produite" else "", if (heat) Fmt.kwh(year?.kwh) else if (configured) Fmt.eur(year?.totalEur) else "–",
                if (heat) noElec else year?.let { Fmt.kwh(it.kwh) }) }
        }
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            MCard {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text("Dernier relevé : ${Fmt.hourLabel(elec?.fetchedAt)}", style = MaterialTheme.typography.bodyMedium)
                        readMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    }
                    Button(onRefreshNow, enabled = !reading) {
                        if (reading) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        else Icon(Icons.Outlined.Refresh, null, Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text(if (reading) "Relevé…" else "Relever maintenant")
                    }
                }
            }
            Section(if (heat) "Chaleur produite par heure" else "Électricité par heure", icon = Icons.Outlined.BarChart) {
                val e = elec
                if (e == null || e.hours.isEmpty()) Text("Pas de données pour ce jour.")
                else {
                    val catByHour = cost?.hours?.associate { it.local to it.category }.orEmpty()
                    val slots = Fmt.hourSlots(e.hours.map { it.local to it.kwh })
                    val colors = (0..23).map { h -> catByHour["%02d:00".format(h)]?.let { b.category(it) } }
                    BarChart(slots, Modifier.clickable { zoom = true }, colors = colors)
                    Text("Toucher le graphe pour l'agrandir et voir le détail d'une heure.",
                        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (catByHour.values.any { it != null }) Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Cats.KEYS.filter { k -> catByHour.values.contains(k) }.forEach { k ->
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                ColorSwatch(b.category(k)); Text(Cats.LABEL.getValue(k), style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                    if (heat) Text("Chaleur produite par la PAC (chauffage, eau chaude, rafraîchissement), mesurée heure par heure. " +
                        "Ce n'est pas de l'électricité : elle n'est pas facturée.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    else Text("Valeurs horaires estimées : Ariston fournit l'électricité par tranches de 2 h, réparties selon le fonctionnement " +
                        "de la PAC relevé toutes les 15 min. Les totaux par tranche et par jour sont exacts.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            if (zoom && elec != null) HourChartDialog(elec!!, cost, onClose = { zoom = false })
            Section("Coût par catégorie", icon = Icons.Outlined.Euro) {
                if (heat) Text("Électricité non fournie par la PAC : aucun coût d'électricité ne peut être calculé. Les kWh affichés sont de la chaleur produite.")
                else if (!configured) Text("Tarif non configuré : un admin doit saisir l'offre dans Réglages > Offre d'électricité.")
                else {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf("Jour", "Mois", "Année").forEachIndexed { i, l -> FilterChip(scope == i, { scope = i }, label = { Text(l) }) }
                    }
                    val (cats, total, kwh) = when (scope) {
                        0 -> Triple(cost?.byCategory.orEmpty(), cost?.energyEur, cost?.kwh)
                        1 -> Triple(month?.byCategory.orEmpty(), month?.energyEur, month?.kwh)
                        else -> Triple(year?.byCategory.orEmpty(), year?.energyEur, year?.kwh)
                    }
                    CategoryTable(cats, scope == 0)
                    HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    Row { Text("Énergie", Modifier.weight(1f), fontWeight = FontWeight.SemiBold); Text(Fmt.kwh(kwh), Modifier.weight(1f)); Text(Fmt.eur(total), fontWeight = FontWeight.SemiBold) }
                    if (scope == 1) month?.subscriptionEur?.let { Row { Text("Abonnement", Modifier.weight(1f)); Text(Fmt.eur(it)) } }
                    if (scope == 2 && (year?.subscriptionEur ?: 0.0) > 0) Row { Text("Abonnements", Modifier.weight(1f)); Text(Fmt.eur(year?.subscriptionEur)) }
                    cost?.offer?.takeIf { scope == 0 }?.let { Text("Offre « $it »", style = MaterialTheme.typography.labelSmall) }
                    if (scope == 1 && (month?.kwhWithoutTariff ?: 0.0) > 0) Text("${Fmt.kwh(month?.kwhWithoutTariff)} sans offre applicable (avant la première date d'effet).",
                        style = MaterialTheme.typography.labelSmall)
                    Text("Montants estimés à partir des kWh horaires estimés.", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            year?.takeIf { it.configured }?.let { y ->
                Section("Année ${y.year}", icon = Icons.Outlined.CalendarMonth) {
                    y.months.forEachIndexed { i, m ->
                        if (m.kwh > 0 || m.totalEur > 0) Row {
                            Text(Fmt.MONTHS[i], Modifier.weight(1f)); Text(Fmt.kwh(m.kwh), Modifier.weight(1f)); if (!heat) Text(Fmt.eur(m.totalEur))
                        }
                    }
                    Row { Text("Total", Modifier.weight(1f), fontWeight = FontWeight.Bold); Text(Fmt.kwh(y.kwh), Modifier.weight(1f)); if (!heat) Text(Fmt.eur(y.totalEur), fontWeight = FontWeight.Bold) }
                }
            }
        }
    }
}

@Composable
private fun CategoryTable(cats: Map<String, CatCost>, withPrice: Boolean) {
    val b = LocalBrand.current
    if (cats.isEmpty()) Text("Aucune consommation chiffrée sur la période.", style = MaterialTheme.typography.bodySmall)
    Cats.KEYS.filter { it in cats }.forEach { k ->
        val c = cats.getValue(k)
        Row(verticalAlignment = Alignment.CenterVertically) {
            ColorSwatch(b.category(k)); Spacer(Modifier.width(8.dp))
            Column(Modifier.weight(1f)) {
                Text(c.label.ifBlank { Cats.LABEL[k].orEmpty() })
                if (withPrice) c.price?.let { Text("${Fmt.num(it, 4)} €/kWh", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
            Text(Fmt.kwh(c.kwh), Modifier.weight(0.8f)); Text(Fmt.eur(c.eur), fontWeight = FontWeight.SemiBold)
        }
    }
}

/** 1.2.8 : graphe « Électricité par heure » agrandi ; un appui sur une barre affiche le détail de l'heure. */
@Composable
private fun HourChartDialog(e: ElecDay, cost: CostDay?, onClose: () -> Unit) {
    val b = LocalBrand.current
    var sel by remember { mutableStateOf<Int?>(null) }
    val slots = Fmt.hourSlots(e.hours.map { it.local to it.kwh })
    val catByHour = cost?.hours?.associate { it.local to it.category }.orEmpty()
    val eurByHour = cost?.hours?.associate { it.local to it.eur }.orEmpty()
    val estByHour = HashMap<String, Boolean>()
    for (h in e.hours) { val k = h.local.substringBefore(':'); estByHour[k] = (estByHour[k] ?: false) || h.estimated }
    val colors = (0..23).map { h -> catByHour["%02d:00".format(h)]?.let { b.category(it) } }
    androidx.compose.ui.window.Dialog(onDismissRequest = onClose, properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(if (e.heat) "Chaleur produite par heure" else "Électricité par heure", Modifier.weight(1f),
                        style = MaterialTheme.typography.titleMedium)
                    TextButton(onClick = onClose) { Text("Fermer") }
                }
                BarChart(slots, Modifier.fillMaxWidth(), colors = colors, onBar = { sel = it })
                val h = sel
                if (h == null) Text("Toucher une barre pour voir le détail de l'heure.", style = MaterialTheme.typography.bodyMedium)
                else {
                    val key = "%02d:00".format(h)
                    val kwh = slots[h]
                    val cat = catByHour[key]
                    val eur = eurByHour[key]
                    val est = estByHour["%02d".format(h)] == true
                    MCard {
                        Text("$h h – ${(h + 1) % 24} h", style = MaterialTheme.typography.titleMedium)
                        Text(if (kwh == null) "Pas de valeur" else "%.3f kWh".format(java.util.Locale.FRANCE, kwh) + (if (est) " (estimé)" else ""))
                        if (!e.heat) Text(if (eur == null) "Prix : –" else "Prix : %.3f €".format(java.util.Locale.FRANCE, eur))
                        if (cat != null) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            ColorSwatch(b.category(cat)); Text(Cats.LABEL[cat] ?: cat)
                        }
                    }
                }
            }
        }
    }
}
