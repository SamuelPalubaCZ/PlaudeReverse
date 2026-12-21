import de.offscribe.core.audio.OggValidator
import de.offscribe.core.audio.InvalidAudioException
import java.io.File

fun main(args: Array<String>) {
    for (name in args) {
        val result = try {
            val validator = OggValidator(1)
            validator.feed(File(name).readBytes())
            val s = validator.finish()
            "accepted missing=${s.missingPages}"
        } catch (_: InvalidAudioException) { "rejected" }
        println("Offscribe ${File(name).name} $result")
    }
}
