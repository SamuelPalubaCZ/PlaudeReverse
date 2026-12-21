import Foundation
@main struct Check {
    static func main() {
        let input = Data([93,0,2,115,3,4,86,6,1,1,8,136,48,0,0,0,0,0,0,68,22,0,4,1])
        for length in [24,22] {
            guard let ad = Advertisement.parse(Data(input.prefix(length))) else { fatalError() }
            precondition(ad.model == 883 && ad.firmware == "1.1.6" && ad.protocolVersion == 22 && !ad.isSupported)
            print(length, ad.model, ad.firmware, ad.protocolVersion, ad.isSupported)
        }
    }
}
