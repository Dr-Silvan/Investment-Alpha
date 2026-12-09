import SwiftUI
import AppKit

final class SignalInfoPresentation: ObservableObject {
    enum Target { case performance, company }
    @Published var target: Target?
    @Published var pinned = false
    @Published var availableHeight:CGFloat = 700
    private var pending: Task<Void, Never>?
    func hover(_ target: Target, inside: Bool) {
        pending?.cancel()
        if inside {
            if self.target != nil { self.target = target; pinned = false }
            else { pending = Task { @MainActor in
                try? await Task.sleep(for: .milliseconds(300))
                guard !Task.isCancelled else { return }
                self.target = target
            } }
        } else { leave() }
    }
    func enterContent() { pending?.cancel() }
    func leave() {
        pending?.cancel()
        guard !pinned else { return }
        pending = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(220))
            guard !Task.isCancelled else { return }
            self.target = nil
        }
    }
    func click(_ target: Target) {
        pending?.cancel()
        if self.target == target && pinned { close() }
        else { self.target = target; pinned = true }
    }
    func close() { pending?.cancel(); target = nil; pinned = false }
    deinit { pending?.cancel() }
}

