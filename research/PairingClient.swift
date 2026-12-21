// Compile-time integration test only. The caller must supply an authorized
// service proxy and a FindMyPairing accessory, not a CoreBluetooth peripheral.
import FindMyPairing

func beginPairing(proxy: any PairingServiceProxy,
                  accessory: any Accessory) async throws -> ObservationStreams {
    let service = PairingService(proxy: proxy)
    return try await service.pairAccessories([accessory])
}
