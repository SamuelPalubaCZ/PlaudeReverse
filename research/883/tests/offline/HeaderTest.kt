import de.offscribe.core.audio.*
import kotlin.test.*

class HeaderTest {
    private fun sample(channels:Int=1, version:Int=2) = ByteArray(512).apply {
        "PLAUD.AI".encodeToByteArray().copyInto(this)
        this[8]=version.toByte()
        this[11]=2
        this[50]=channels.toByte()
        this[54]=15
    }
    private fun invalid(b:ByteArray) {
        assertFailsWith<InvalidAudioException> { PlaudAudioHeader.parse(b) }
    }
    @Test fun mono() {
        val h=PlaudAudioHeader.parse(sample())
        assertEquals(2,h.version)
        assertEquals(1,h.channels)
        assertEquals(15L,h.durationSeconds)
    }
    @Test fun stereo() { assertEquals(2,PlaudAudioHeader.parse(sample(2)).channels) }
    @Test fun truncated() { invalid(sample().copyOf(511)) }
    @Test fun unknownVersion() { invalid(sample(version=3)) }
    @Test fun invalidSize() { invalid(sample().apply {this[11]=1}) }
    @Test fun wrongMagic() { invalid(sample().apply {this[0]=0}) }
    @Test fun noChannels() { invalid(sample(0)) }
    @Test fun unsupportedChannels() { invalid(sample(3)) }
}
