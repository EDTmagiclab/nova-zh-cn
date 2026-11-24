using Avalonia;
using Avalonia.Media;

namespace Gx80Installer.ViewModels;

/// <summary>A warning or problem shown above the current screen (everything else stays in the details).</summary>
public sealed class BannerVM
{
    public string Text { get; }
    public bool Problem { get; }
    public BannerVM(string text, bool problem) { Text = text; Problem = problem; }
    public IBrush Foreground => new SolidColorBrush(Color.Parse(Problem ? "#E5484D" : "#C77700"));
    public IBrush Background => new SolidColorBrush(Color.Parse(Problem ? "#1FE5484D" : "#22F5A524"));
}

/// <summary>One numbered instruction on a screen.</summary>
public sealed class ActionVM
{
    public int Number { get; init; }
    public string Text { get; init; } = "";
}

/// <summary>One of the big stages along the top.</summary>
public sealed class PhaseVM : Observable
{
    private static readonly IBrush Accent = new SolidColorBrush(Color.Parse("#4F7CFF"));
    private static readonly IBrush Done = new SolidColorBrush(Color.Parse("#2FA36B"));
    private static readonly IBrush Idle = new SolidColorBrush(Color.Parse("#8A93A6"));
    private static readonly IBrush IdleLine = new SolidColorBrush(Color.Parse("#558A93A6"));

    private int _state;                         // 0 upcoming, 1 current, 2 done
    public int Index { get; init; }
    public string Name { get; init; } = "";
    public bool IsFirst { get; init; }
    public bool IsLast { get; init; }
    public int State { get => _state; set { if (Set(ref _state, value)) RaiseAll(); } }
    private void RaiseAll() { foreach (var n in new[] { nameof(Glyph), nameof(Fill), nameof(Ring), nameof(NumberBrush), nameof(IsUpcoming), nameof(IsCurrentPhase), nameof(LabelWeight), nameof(LeftLine), nameof(RightLine), nameof(Size), nameof(Radius) }) Raise(n); }

    public string Glyph => State == 2 ? "✓" : (Index + 1).ToString();
    public IBrush Fill => State == 2 ? Done : State == 1 ? Accent : Brushes.Transparent;
    public IBrush Ring => State == 2 ? Done : State == 1 ? Accent : Idle;
    public IBrush NumberBrush => State == 0 ? Idle : Brushes.White;
    public bool IsUpcoming => State == 0;
    public bool IsCurrentPhase => State == 1;
    public FontWeight LabelWeight => State == 1 ? FontWeight.Bold : FontWeight.Medium;
    public IBrush LeftLine => IsFirst ? Brushes.Transparent : (State >= 1 ? Done : IdleLine);
    public IBrush RightLine => IsLast ? Brushes.Transparent : (State == 2 ? Done : IdleLine);
    public double Size => State == 1 ? 46 : 36;
    public CornerRadius Radius => new(Size / 2);
}

/// <summary>One choice in a "pick one" question (for example several SD cards).</summary>
public sealed class OptionVM
{
    public int Index { get; init; }
    public string Text { get; init; } = "";
}
