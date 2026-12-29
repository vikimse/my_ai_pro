import SwiftUI

/// The Python worker advances the stage only after completing the preceding call.
struct ActiveMarker: View {
    let color: Color
    @State private var rotating = false
    @Environment(\.accessibilityReduceMotion) private var reducedMotion
    var body: some View {
        Image(systemName:"arrow.triangle.2.circlepath").foregroundStyle(color)
            .rotationEffect(.degrees(rotating ? 360 : 0))
            .onAppear {
                guard !reducedMotion else { return }
                withAnimation(.linear(duration:1.3).repeatForever(autoreverses:false)) { rotating = true }
            }
    }
}

struct WorkflowCard: View {
    let event: Reply
    let started: Date
    private var stage: Int { event.stage ?? 0 }
    private var running: Bool { event.state == "running" || event.state == "waiting" }
    private var color: Color {
        switch event.state {
        case "failed": return .red
        case "waiting", "delayed": return .orange
        case "done": return .green
        default: return .indigo
        }
    }

    @ViewBuilder private func marker(_ index: Int) -> some View {
        if index < stage {
            Image(systemName:"checkmark.circle.fill").foregroundStyle(.green)
        } else if index > stage {
            Image(systemName:"circle").foregroundStyle(.tertiary)
        } else if running {
            ActiveMarker(color: color)
        } else {
            Image(systemName:event.state == "failed" ? "xmark.circle.fill" : "clock.fill")
                .foregroundStyle(color)
        }
    }

    var body: some View {
        let steps = event.stages ?? []
        let action = event.action == "remove" ? "Remove" : "Add"
        VStack(alignment:.leading, spacing:11) {
            HStack {
                Text(action + " · " + (event.symbol ?? "")).font(.headline)
                Spacer()
                TimelineView(.periodic(from:started, by:1)) { clock in
                    let elapsed = running ? max(0,Int(clock.date.timeIntervalSince(started))) : (event.seconds ?? 0)
                    Text(String(format:"%02d:%02d",elapsed / 60,elapsed % 60))
                        .monospacedDigit().foregroundStyle(.secondary)
                }
            }
            Text(event.name ?? "").font(.callout).foregroundStyle(.secondary)
            ProgressView(value:Double(stage),total:Double(max(1,steps.count)))
                .tint(color).animation(.easeInOut(duration:0.25),value:stage)
            ForEach(steps.indices,id:\.self) { index in
                HStack(spacing:10) {
                    marker(index).frame(width:18,height:18)
                    Text(steps[index]).fontWeight(index==stage ? .semibold : .regular)
                        .foregroundStyle(index > stage ? .secondary : .primary)
                    Spacer()
                }
            }
            Divider()
            HStack {
                Text(event.state == "done" ? "Completed" : event.state == "failed" ? "Stopped" :
                    event.state == "delayed" ? "Awaiting verification" : "Step \(stage+1) of \(steps.count)")
                    .fontWeight(.semibold).foregroundStyle(color)
                Spacer()
                if let before = event.before, let after = event.after, stage >= 4 {
                    Text("\(before) → \(after) holdings").font(.callout)
                }
            }
            Text(event.text).font(.callout).foregroundStyle(.secondary)
                .fixedSize(horizontal:false,vertical:true)
            if let sha = event.commit { Text("Commit " + sha).font(.caption.monospaced()) }
        }.frame(maxWidth:420).accessibilityElement(children:.combine)
    }
}
