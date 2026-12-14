@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package fr.mapac.app.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import fr.mapac.app.net.Plage

/** Bandeau violet arrondi en bas (titre blanc, sous-titre, actions à droite). */
@Composable
fun Header(title: String, subtitle: String? = null, leading: (@Composable () -> Unit)? = null,
           actions: @Composable RowScope.() -> Unit = {}, extra: @Composable ColumnScope.() -> Unit = {}) {
    val b = LocalBrand.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(bottomStart = 32.dp, bottomEnd = 32.dp)).background(b.header)
        .statusBarsPadding().padding(start = 20.dp, end = 8.dp, top = 8.dp, bottom = 22.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            leading?.invoke()
            Column(Modifier.weight(1f).padding(top = 12.dp)) {
                Text(title, color = b.onHeader, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold,
                    maxLines = 2, overflow = TextOverflow.Ellipsis)
                subtitle?.let { Text(it, color = b.onHeader.copy(alpha = 0.82f), style = MaterialTheme.typography.bodyMedium) }
            }
            actions()
        }
        extra()
    }
}

/** Carte blanche très arrondie avec ombre légère. */
@Composable
fun MCard(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, pad: Dp = 18.dp, content: @Composable ColumnScope.() -> Unit) {
    val colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    val elev = CardDefaults.cardElevation(defaultElevation = if (LocalBrand.current.dark) 0.dp else 3.dp)
    val inner: @Composable ColumnScope.() -> Unit = {
        Column(Modifier.padding(pad), verticalArrangement = Arrangement.spacedBy(10.dp), content = content)
    }
    if (onClick != null) Card(onClick, modifier.fillMaxWidth(), shape = RoundedCornerShape(24.dp), colors = colors, elevation = elev, content = inner)
    else Card(modifier.fillMaxWidth(), shape = RoundedCornerShape(24.dp), colors = colors, elevation = elev, content = inner)
}

/** Ancienne API : carte avec titre. */
@Composable
fun Section(title: String, modifier: Modifier = Modifier, icon: ImageVector? = null, content: @Composable ColumnScope.() -> Unit) {
    MCard(modifier) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            icon?.let { IconBadge(it) }
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        }
        content()
    }
}

/** Icône au trait violet dans une pastille. */
@Composable
fun IconBadge(icon: ImageVector, tint: Color = MaterialTheme.colorScheme.primary, size: Dp = 40.dp) {
    Box(Modifier.size(size).clip(RoundedCornerShape(14.dp)).background(LocalBrand.current.iconBg), contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(size * 0.55f))
    }
}

/** Ligne de liste avec icône et chevron. */
@Composable
fun ListRow(icon: ImageVector, title: String, subtitle: String? = null, dot: Boolean = false, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).clickable(role = Role.Button, onClick = onClick).padding(vertical = 10.dp, horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        IconBadge(icon)
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                if (dot) { Spacer(Modifier.width(6.dp)); Dot() }
            }
            subtitle?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null, tint = MaterialTheme.colorScheme.primary)
    }
}

/** Petit point d'accent jaune. */
@Composable
fun Dot(color: Color = LocalBrand.current.yellow, size: Dp = 8.dp) = Box(Modifier.size(size).clip(CircleShape).background(color))

/** Pastille de texte (accent jaune par défaut). */
@Composable
fun Pill(text: String, color: Color = LocalBrand.current.yellow, onColor: Color = Color(0xFF1D1D35)) {
    Text(text, Modifier.clip(RoundedCornerShape(50)).background(color).padding(horizontal = 10.dp, vertical = 3.dp),
        color = onColor, style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.SemiBold)
}

/** Carte du carrousel horizontal, avec bandeau de couleur en haut. */
@Composable
fun BandCard(band: Color, icon: ImageVector, title: String, value: String, sub: String? = null, width: Dp = 156.dp, onClick: (() -> Unit)? = null) {
    MCard(Modifier.width(width), onClick = onClick, pad = 0.dp) {
        Box(Modifier.fillMaxWidth().height(8.dp).background(band))
        Column(Modifier.padding(start = 16.dp, end = 16.dp, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            IconBadge(icon, size = 34.dp)
            Text(title, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(value, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, maxLines = 1)
            sub?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2) }
        }
    }
}

@Composable
fun Field(label: String, value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier,
          password: Boolean = false, number: Boolean = false, singleLine: Boolean = true) {
    OutlinedTextField(value, onChange, label = { Text(label) }, singleLine = singleLine, modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = MaterialTheme.colorScheme.outlineVariant),
        visualTransformation = if (password) PasswordVisualTransformation() else VisualTransformation.None,
        keyboardOptions = KeyboardOptions(keyboardType = when {
            password -> KeyboardType.Password; number -> KeyboardType.Decimal; else -> KeyboardType.Text }))
}

/** Sélecteur de jours : 7 pastilles rondes, retour à la ligne automatique (samedi et dimanche toujours visibles). */
@Composable
fun DaysPicker(days: Set<Int>, onChange: (Set<Int>) -> Unit, modifier: Modifier = Modifier) {
    FlowRow(modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        for (d in 1..7) DayChip(Fmt.DAY_SHORT[d - 1], d in days, Fmt.DAY_NAMES[d - 1]) { onChange(if (d in days) days - d else days + d) }
    }
}

@Composable
fun DayChip(label: String, selected: Boolean, description: String, dot: Boolean = false, onClick: () -> Unit) {
    val c = MaterialTheme.colorScheme
    Box(Modifier.size(width = 40.dp, height = 40.dp).clip(RoundedCornerShape(14.dp))
        .background(if (selected) c.primary else c.surfaceVariant)
        .clickable(role = Role.Checkbox, onClickLabel = description, onClick = onClick), contentAlignment = Alignment.Center) {
        Text(label, color = if (selected) c.onPrimary else c.onSurfaceVariant, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
        if (dot) Box(Modifier.align(Alignment.TopEnd).padding(5.dp)) { Dot(size = 6.dp) }
    }
}

@Composable
fun Confirm(text: String, onDismiss: () -> Unit, onOk: () -> Unit) {
    AlertDialog(onDismissRequest = onDismiss, text = { Text(text) },
        confirmButton = { TextButton({ onOk(); onDismiss() }) { Text("Confirmer") } },
        dismissButton = { TextButton(onDismiss) { Text("Annuler") } })
}

/** Histogramme horaire ; couleur par barre optionnelle (catégorie d'heures). */
@Composable
fun BarChart(values: List<Double?>, modifier: Modifier = Modifier, colors: List<Color?>? = null, onBar: ((Int) -> Unit)? = null) {
    val color = MaterialTheme.colorScheme.primary
    val axis = MaterialTheme.colorScheme.outlineVariant
    val max = (values.filterNotNull().maxOrNull() ?: 0.0).coerceAtLeast(0.001)
    val tap = if (onBar == null) modifier else modifier.pointerInput(values.size) {
        detectTapGestures { o -> if (values.isNotEmpty()) onBar((o.x / (size.width.toFloat() / values.size)).toInt().coerceIn(0, values.size - 1)) }
    }
    Canvas(tap.fillMaxWidth().height(140.dp)) {
        val w = size.width / values.size
        values.forEachIndexed { i, v ->
            if (v != null && v > 0) {
                val h = (v / max * (size.height - 4)).toFloat()
                drawRoundRect(colors?.getOrNull(i) ?: color, Offset(i * w + w * 0.18f, size.height - h), Size(w * 0.64f, h), CornerRadius(w * 0.3f))
            }
        }
        drawLine(axis, Offset(0f, size.height), Offset(size.width, size.height), 2f)
    }
    // 1.2.7 : chaque libellé est centré sous sa barre (SpaceBetween décalait « 6 h », « 12 h », « 18 h » vers la gauche, jusqu'à ~1 h)
    Row(Modifier.fillMaxWidth()) {
        for (h in 0 until values.size.coerceAtLeast(1)) {
            Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                val lab = when (h) { 0 -> "0 h"; 6 -> "6 h"; 12 -> "12 h"; 18 -> "18 h"; 23 -> "23 h"; else -> null }
                if (lab != null) Text(lab, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, softWrap = false, modifier = Modifier.wrapContentWidth(unbounded = true))
            }
        }
    }
}

/** Frise d'une journée (0 h → 24 h) : plages colorées selon la consigne. */
@Composable
fun DayBar(plages: List<Plage>, modifier: Modifier = Modifier, height: Dp = 14.dp) {
    val track = MaterialTheme.colorScheme.surfaceVariant
    val tick = MaterialTheme.colorScheme.outlineVariant
    Canvas(modifier.fillMaxWidth().height(height)) {
        val r = CornerRadius(size.height / 2)
        drawRoundRect(track, cornerRadius = r)
        for (h in listOf(6, 12, 18)) drawLine(tick, Offset(size.width * h / 24f, 0f), Offset(size.width * h / 24f, size.height), 1.5f)
        fun seg(a: Int, b: Int, c: Color) = drawRoundRect(c, Offset(size.width * a / 1440f, 0f), Size(size.width * (b - a) / 1440f, size.height), r)
        for (p in plages) {
            val c = tempColor(p.temp)
            if (p.end > p.start) seg(p.start, p.end, c) else { seg(p.start, 1440, c); if (p.end > 0) seg(0, p.end, c) }
        }
    }
}

/** Vue semaine : une frise par jour, lundi → dimanche. */
@Composable
fun WeekTimeline(day: (Int) -> List<Plage>, modifier: Modifier = Modifier, highlight: Int? = null, onDay: ((Int) -> Unit)? = null) {
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        for (d in 1..7) {
            val sel = d == highlight
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp))
                .then(if (onDay != null) Modifier.clickable { onDay(d) } else Modifier)
                .background(if (sel) MaterialTheme.colorScheme.primaryContainer else Color.Transparent).padding(horizontal = 4.dp, vertical = 2.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text(Fmt.DAY_SHORT[d - 1], Modifier.width(34.dp), style = MaterialTheme.typography.labelMedium,
                    fontWeight = if (sel) FontWeight.Bold else FontWeight.Normal)
                DayBar(day(d), Modifier.weight(1f))
            }
        }
        Row(Modifier.fillMaxWidth().padding(start = 38.dp), horizontalArrangement = Arrangement.SpaceBetween) {
            listOf("0 h", "6 h", "12 h", "18 h", "24 h").forEach { Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
    }
}

/** Légende des couleurs de consigne. */
@Composable
fun TempLegend(temps: List<Double>) {
    val list = temps.distinct().sorted()
    if (list.isEmpty()) return
    androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        list.forEach { t ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Box(Modifier.size(10.dp).clip(CircleShape).background(tempColor(t)))
                Text(Fmt.temp(t), style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

@Composable
fun VSpace(h: Dp) = Spacer(Modifier.height(h))

@Composable
fun ColorSwatch(color: Color, modifier: Modifier = Modifier) = Box(modifier.size(12.dp).clip(CircleShape).background(color))

