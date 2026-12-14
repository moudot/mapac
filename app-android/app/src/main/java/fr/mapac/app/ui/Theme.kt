package fr.mapac.app.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.unit.dp

/** Charte Ma PAC : bandeau violet, cartes blanches très arrondies, accents jaunes. */
object Palette {
    val Violet = Color(0xFF5A5AE6)
    val VioletDark = Color(0xFF3E3EB8)
    val VioletLight = Color(0xFF9C9CFF)
    val Yellow = Color(0xFFFFC20E)
    val Green = Color(0xFF2EBD85)
    val Blue = Color(0xFF3FA7F5)
    val Red = Color(0xFFE5484D)
}

@Immutable
data class Brand(
    val header: Color, val onHeader: Color, val yellow: Color, val green: Color, val iconBg: Color,
    val subtle: Color, val dark: Boolean,
) {
    /** Couleur d'une catégorie d'heures. */
    fun category(key: String?): Color = when (key) {
        "creuses" -> Palette.Blue
        "vertes" -> green
        else -> if (dark) Palette.VioletLight else Palette.Violet
    }
}

val LocalBrand = staticCompositionLocalOf {
    Brand(Palette.Violet, Color.White, Palette.Yellow, Palette.Green, Color(0xFFECECFD), Color(0xFF6E6E87), false)
}

/** Couleur d'une consigne : bleu (frais) → violet → orange (chaud). */
fun tempColor(t: Double): Color {
    val x = ((t - 15.0) / 8.0).coerceIn(0.0, 1.0).toFloat()
    return if (x < 0.5f) lerp(Color(0xFF4FA3F7), Color(0xFF7A6CF0), x * 2) else lerp(Color(0xFF7A6CF0), Color(0xFFFF8A3D), (x - 0.5f) * 2)
}

private val Light = lightColorScheme(
    primary = Palette.Violet, onPrimary = Color.White, primaryContainer = Color(0xFFE4E4FC), onPrimaryContainer = Color(0xFF1E1E6E),
    secondary = Palette.Yellow, onSecondary = Color(0xFF1D1D35), secondaryContainer = Color(0xFFFFF0C2), onSecondaryContainer = Color(0xFF3D2E00),
    tertiary = Palette.Green, background = Color(0xFFF4F5FA), onBackground = Color(0xFF1D1D35),
    surface = Color.White, onSurface = Color(0xFF1D1D35), surfaceVariant = Color(0xFFEEEFF6), onSurfaceVariant = Color(0xFF5E5E78),
    surfaceContainer = Color.White, surfaceContainerLow = Color.White, surfaceContainerHigh = Color(0xFFF7F7FC),
    surfaceContainerHighest = Color(0xFFEEEFF6), outline = Color(0xFFC9CADB), outlineVariant = Color(0xFFE3E4EF),
    error = Palette.Red,
)
private val Dark = darkColorScheme(
    primary = Color(0xFF9C9CFF), onPrimary = Color(0xFF15156A), primaryContainer = Color(0xFF3A3AA8), onPrimaryContainer = Color(0xFFE4E4FC),
    secondary = Palette.Yellow, onSecondary = Color(0xFF2B2000), secondaryContainer = Color(0xFF5A4500), onSecondaryContainer = Color(0xFFFFE08A),
    tertiary = Palette.Green, background = Color(0xFF12121C), onBackground = Color(0xFFE6E6F2),
    surface = Color(0xFF1E1E2C), onSurface = Color(0xFFE6E6F2), surfaceVariant = Color(0xFF2A2A3B), onSurfaceVariant = Color(0xFFB4B4CC),
    surfaceContainer = Color(0xFF1E1E2C), surfaceContainerLow = Color(0xFF1E1E2C), surfaceContainerHigh = Color(0xFF262636),
    surfaceContainerHighest = Color(0xFF2E2E40), outline = Color(0xFF55556E), outlineVariant = Color(0xFF34344A),
    error = Color(0xFFFF8A8E),
)

private val MaPacShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp), small = RoundedCornerShape(12.dp), medium = RoundedCornerShape(18.dp),
    large = RoundedCornerShape(24.dp), extraLarge = RoundedCornerShape(28.dp),
)

@Composable
fun MaPacTheme(dark: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    val brand = if (dark) Brand(Color(0xFF2B2B7A), Color.White, Palette.Yellow, Palette.Green, Color(0xFF2E2E52), Color(0xFFA0A0BA), true)
    else Brand(Palette.Violet, Color.White, Palette.Yellow, Palette.Green, Color(0xFFECECFD), Color(0xFF6E6E87), false)
    CompositionLocalProvider(LocalBrand provides brand) {
        MaterialTheme(colorScheme = if (dark) Dark else Light, shapes = MaPacShapes, content = content)
    }
}
