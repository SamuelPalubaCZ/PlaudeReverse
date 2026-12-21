import de.offscribe.core.audio.*
import java.io.File
import kotlin.math.abs

// Synthetic media only. FFmpeg decodes Opus, not the phone's native audio library.
fun main(args: Array<String>) {
    val ogg=File(args[0]).readBytes()
    val validator=OggValidator(1)
    val demux=OggOpusDemuxer()
    var packets=0
    ogg.asList().chunked(317).forEach {
        validator.feed(it.toByteArray())
        packets+=demux.feed(it.toByteArray()).size
    }
    demux.finish()
    val duration=validator.finish().durationSeconds
    check(demux.ended && packets>0 && abs(duration-3.0)<0.002)
    val pcm=WavReader.read(File(args[1]).readBytes())
    check(pcm.sampleRate==16000 && pcm.samples.size==48000 && pcm.samples.any {abs(it)>0.01})
    println("Ogg: $packets packets, $duration s; WAV: ${pcm.samples.size} samples at ${pcm.sampleRate} Hz")
    val bad=ogg.copyOf(ogg.size-13)
    check(runCatching { OggValidator(1).apply { feed(bad) }.finish() }.exceptionOrNull() is InvalidAudioException)
    println("Truncated Ogg rejected")
}
