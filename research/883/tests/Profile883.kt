import de.offscribe.core.diagnostics.*
import de.offscribe.core.plaud.*

// Only synthetic identifiers. No platform, radio, account or file transfer.
fun main() {
    val sample = byteArrayOf(93,0,2,115,3,4,86,6,1,1,8,-120,48,0,0,0,0,0,0,68,22,0,4,1)
    fun diagnose(b: ByteArray) = PlaudDiagnostics.diagnose(
        ScanObservation.fromRawManufacturerData("fixture",null,-60,b,emptyList()))
    fun test(label: String, data: ByteArray, expected: Verdict) {
        val d = diagnose(data)
        val a = d.advertisement
        check(d.verdict == expected)
        if (expected == Verdict.SUPPORTED) {
            check(a != null && a.project == 883 && a.model == PlaudModel.NOTE_PRO)
            check(a.protocolVersion == 22 && !a.usesVerifiedProtocol)
        }
        println("$label | ${d.verdict} | ${a?.project} | ${a?.protocolVersion} | ${a?.usesVerifiedProtocol}")
    }
    test("reference", sample, Verdict.SUPPORTED)
    val android = PlaudDiagnostics.diagnose(ScanObservation("fixture",null,-60,
        mapOf(93 to sample.copyOfRange(2,sample.size)),emptyList()))
    check(android.advertisement == diagnose(sample).advertisement)
    println("Android and iOS input shapes match")
    test("firmware unspecified", sample.copyOf().apply { fill(0,6,10) }, Verdict.SUPPORTED)
    test("length 22", sample.copyOf(22), Verdict.SUPPORTED)
    test("length 21", sample.copyOf(21), Verdict.UNKNOWN_FORMAT)
    test("no manufacturer data", byteArrayOf(), Verdict.NOT_PLAUD)
}
