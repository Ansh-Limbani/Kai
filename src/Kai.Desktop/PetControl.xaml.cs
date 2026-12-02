using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace Kai.Desktop;

public partial class PetControl : System.Windows.Controls.UserControl
{
    private readonly Storyboard _bob;
    private readonly Storyboard _flame;
    private readonly Storyboard _pulse;

    public PetControl()
    {
        InitializeComponent();
        _bob = (Storyboard)Resources["Bob"];
        _flame = (Storyboard)Resources["Flame"];
        _pulse = (Storyboard)Resources["Pulse"];
        Loaded += (_, _) => { _bob.Begin(this, true); _flame.Begin(this, true); };
    }

    public void SetAwake(bool awake)
    {
        AwakeRing.Stroke = new SolidColorBrush((System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString(awake ? "#FFF0A0" : "#FF9E27"));
        if (awake) _pulse.Begin(this, true); else _pulse.Remove(this);
    }

    public void SetListening(bool listening)
    {
        if (listening) { _bob.Resume(this); _flame.Resume(this); }
        else { _bob.Pause(this); _flame.Pause(this); }
    }
}
