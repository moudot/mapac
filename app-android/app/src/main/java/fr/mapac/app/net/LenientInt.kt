package fr.mapac.app.net

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerializationException
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.JsonDecoder
import kotlinx.serialization.json.JsonPrimitive
import kotlin.math.roundToInt

/**
 * Entier tolérant : la vraie API Ariston renvoie ses énumérations en flottants (« plant_mode »: 2.0).
 * Accepte 2, 2.0, "2" et "2.0" ; refuse le reste (erreur explicite, jamais de plantage).
 */
object LenientIntSerializer : KSerializer<Int> {
    override val descriptor = PrimitiveSerialDescriptor("fr.mapac.LenientInt", PrimitiveKind.INT)
    override fun serialize(encoder: Encoder, value: Int) = encoder.encodeInt(value)
    override fun deserialize(decoder: Decoder): Int {
        val p = (decoder as? JsonDecoder)?.decodeJsonElement() as? JsonPrimitive ?: return decoder.decodeInt()
        return p.content.toIntOrNull()
            ?: p.content.toDoubleOrNull()?.takeIf { it.isFinite() }?.roundToInt()
            ?: throw SerializationException("entier attendu, reçu « ${p.content.take(20)} »")
    }
}
