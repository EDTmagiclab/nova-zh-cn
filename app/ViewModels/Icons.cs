using System.Collections.Generic;
using Avalonia.Media;

namespace Gx80Installer.ViewModels;

/// <summary>Simple line icons on a 24 x 24 grid (stroked, no fill).</summary>
public static class Icons
{
    private static readonly Dictionary<string, string> Data = new()
    {
        ["usb"] = "M12,3 V16.5 M12,13 L7,9.5 V7.5 M12,10.5 L17,8 V6 M12,16.5 m-2.2,2.7 a2.2,2.2 0 1,0 4.4,0 a2.2,2.2 0 1,0 -4.4,0 M10.5,1.8 h3 v3 h-3 z M17,6 m-1.3,0 a1.3,1.3 0 1,0 2.6,0 a1.3,1.3 0 1,0 -2.6,0",
        ["card"] = "M7,2.5 H15 L19.5,7 V20.5 A1,1 0 0 1 18.5,21.5 H7 A1,1 0 0 1 6,20.5 V3.5 A1,1 0 0 1 7,2.5 Z M9.5,6 V9.5 M12,6 V9.5 M14.5,6 V9.5",
        ["battery"] = "M3,8 H18 A1,1 0 0 1 19,9 V15 A1,1 0 0 1 18,16 H3 A1,1 0 0 1 2,15 V9 A1,1 0 0 1 3,8 Z M19,10.5 H21.5 V13.5 H19 M5,10.5 V13.5 M8,10.5 V13.5 M11,10.5 V13.5",
        ["camera"] = "M3,8 A1,1 0 0 1 4,7 H7.5 L9,4.5 H15 L16.5,7 H20 A1,1 0 0 1 21,8 V18 A1,1 0 0 1 20,19 H4 A1,1 0 0 1 3,18 Z M12,13 m-3.5,0 a3.5,3.5 0 1,0 7,0 a3.5,3.5 0 1,0 -7,0",
        ["chip"] = "M7,7 H17 V17 H7 Z M10,10 H14 V14 H10 Z M9,3 V7 M12,3 V7 M15,3 V7 M9,17 V21 M12,17 V21 M15,17 V21 M3,9 H7 M3,12 H7 M3,15 H7 M17,9 H21 M17,12 H21 M17,15 H21",
        ["power"] = "M12,3 V11 M7,6.5 A8,8 0 1 0 17,6.5",
        ["alert"] = "M12,3.5 L21.5,20 H2.5 Z M12,10 V14.5 M12,17.2 V17.3",
        ["check"] = "M5,12.5 L10,17.5 L19.5,7",
        ["info"] = "M12,12 m-9,0 a9,9 0 1,0 18,0 a9,9 0 1,0 -18,0 M12,11 V16.5 M12,7.6 V7.7",
    };

    public static Geometry Get(string key) => Geometry.Parse(Data.TryGetValue(key, out var d) ? d : Data["info"]);
}
