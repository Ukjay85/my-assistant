// The installer and uninstaller for My Assistant on Windows. It installs for the signed-in person only,
// so it never asks for an administrator password. Built by build.py, which puts the program inside it.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

class Stop : Exception
{
    public Stop(string message) : base(message) { }
}

static class Setup
{
    public const string Name = "My Assistant";
    const string Version = "1.1";
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\MyAssistant";
    const string Open_ = "My Assistant seems to be open. Close it (right-click the bell by the clock and choose Quit), then try again.";
    static readonly string[] Parts = { "Lib", "DLLs", "tcl", "app" };  // Lib is from older versions

    public static string Dir;
    public static bool KeptIcon;
    static string desktop, startMenu, startup, log;
    static bool silent;

    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();

    static string Arg(string[] args, string name)
    {
        foreach (string a in args)
            if (a.StartsWith(name, StringComparison.OrdinalIgnoreCase)) return a.Substring(name.Length).Trim('"');
        return null;
    }

    static bool Has(string[] args, string name)
    {
        foreach (string a in args)
            if (string.Equals(a, name, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    [STAThread]
    static int Main(string[] args)
    {
        try { SetProcessDPIAware(); } catch (EntryPointNotFoundException) { }
        Application.EnableVisualStyles();
        silent = Has(args, "/silent");
        log = Arg(args, "/log=");
        bool removing = Has(args, "/uninstall");
        string links = Arg(args, "/links=");  // for testing: put the icons in another folder
        desktop = links == null ? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory) : Path.Combine(links, "Desktop");
        startMenu = links == null ? Environment.GetFolderPath(Environment.SpecialFolder.Programs) : Path.Combine(links, "Start");
        startup = links == null ? Environment.GetFolderPath(Environment.SpecialFolder.Startup) : Path.Combine(links, "Startup");
        try
        {
            Dir = Arg(args, "/dir=");
            if (Dir == null)
                Dir = removing ? Application.StartupPath : (Installed() ?? Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", Name));
            Dir = Path.GetFullPath(Dir).TrimEnd('\\');
            if (removing) return Remove(Has(args, "/deletedata"));
            if (silent)
            {
                Install(null);
                if (!Has(args, "/norun")) Open();
                return 0;
            }
            string picture = Arg(args, "/picture=");  // for testing: save how the window looks, without showing it
            using (Window window = new Window())
            {
                if (picture == null) Application.Run(window);
                else window.Pictures(picture);
            }
            return 0;
        }
        catch (Exception e)
        {
            Say(e is Stop ? e.Message : "Setup could not finish.\n\n" + e.Message, true);
            return 2;
        }
    }

    public static void Say(string text, bool problem)
    {
        if (log != null) File.AppendAllText(log, text + Environment.NewLine);
        if (!silent) MessageBox.Show(text, Name, MessageBoxButtons.OK, problem ? MessageBoxIcon.Warning : MessageBoxIcon.Information);
    }

    static bool Ours(string folder)
    {
        return File.Exists(Path.Combine(folder, "app", "installed.txt"));
    }

    /// <summary>Where it is installed already, or null.</summary>
    public static string Installed()
    {
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Key))
        {
            string where = k == null ? null : k.GetValue("InstallLocation") as string;
            return !string.IsNullOrEmpty(where) && Ours(where) ? where : null;
        }
    }

    static string Data()
    {
        string roaming = Environment.GetEnvironmentVariable("APPDATA");
        if (string.IsNullOrEmpty(roaming)) roaming = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        return Path.Combine(roaming, Name);
    }

    // ----- closing a copy that is open -----

    static TcpClient Connect()
    {
        int port;
        if (!int.TryParse(Environment.GetEnvironmentVariable("ASSISTANT_PORT"), out port)) port = 47615;
        TcpClient c = new TcpClient();
        try
        {
            IAsyncResult r = c.BeginConnect("127.0.0.1", port, null, null);
            if (r.AsyncWaitHandle.WaitOne(1000) && c.Connected) return c;
        }
        catch (SocketException) { }
        c.Close();
        return null;
    }

    static void CloseOpenCopy()
    {
        for (int tries = 0; tries < 3; tries++)
        {
            TcpClient c = Connect();
            if (c == null) return;
            try
            {
                using (c)
                {
                    NetworkStream s = c.GetStream();
                    s.ReadTimeout = 2000;
                    byte[] hello = new byte[64];
                    int n = s.Read(hello, 0, hello.Length);
                    if (!Encoding.ASCII.GetString(hello, 0, n).StartsWith("my-assistant")) return;  // another program
                    s.Write(Encoding.ASCII.GetBytes("quit"), 0, 4);
                }
            }
            catch (IOException) { }
            catch (SocketException) { }
            for (int i = 0; i < 50; i++)
            {
                Thread.Sleep(200);
                TcpClient again = Connect();
                if (again == null)
                {
                    Thread.Sleep(700);  // let it finish closing its files
                    return;
                }
                again.Close();
            }
        }
    }

    /// <summary>Files can stay busy for a moment after a program closes, so try for a few seconds.</summary>
    static void Busy(Action job)
    {
        for (int tries = 0; ; tries++)
        {
            try
            {
                job();
                return;
            }
            catch (Exception e)
            {
                if (!(e is IOException || e is UnauthorizedAccessException) || e is DirectoryNotFoundException || e is FileNotFoundException) throw;
                if (tries == 12) throw new Stop(Open_);
                Thread.Sleep(300);
            }
        }
    }

    static void Wipe(string folder)
    {
        if (!Directory.Exists(folder)) return;
        foreach (string f in Directory.GetFiles(folder, "*", SearchOption.AllDirectories))
            File.SetAttributes(f, FileAttributes.Normal);
        Busy(delegate { Directory.Delete(folder, true); });
    }

    // ----- installing -----

    public static void Install(Action<int> progress)
    {
        bool update = Ours(Dir);
        if (Directory.Exists(Dir) && !update && Directory.GetFileSystemEntries(Dir).Length > 0)
            throw new Stop("The folder " + Dir + " already has other things in it, so nothing was changed.");
        CloseOpenCopy();
        if (update)
            foreach (string part in Parts) Wipe(Path.Combine(Dir, part));
        Directory.CreateDirectory(Dir);
        long size = 0;
        using (Stream packed = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (ZipArchive zip = new ZipArchive(packed, ZipArchiveMode.Read))
        {
            int done = 0;
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string to = Path.GetFullPath(Path.Combine(Dir, entry.FullName));
                if (!to.StartsWith(Dir + "\\", StringComparison.OrdinalIgnoreCase)) throw new Stop("The installer file is damaged.");
                if (entry.FullName.EndsWith("/"))
                    Directory.CreateDirectory(to);
                else
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(to));
                    ZipArchiveEntry one = entry;
                    Busy(delegate { one.ExtractToFile(to, true); });
                    size += entry.Length;
                }
                if (progress != null && ++done % 20 == 0) progress(done * 100 / zip.Entries.Count);
            }
        }
        string me = Path.GetFullPath(Application.ExecutablePath), remover = Path.Combine(Dir, "Uninstall.exe");
        if (!string.Equals(me, remover, StringComparison.OrdinalIgnoreCase)) Busy(delegate { File.Copy(me, remover, true); });
        KeptIcon = !Link(desktop);
        Link(startMenu);
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Key))
        {
            k.SetValue("DisplayName", Name);
            k.SetValue("DisplayVersion", Version);
            k.SetValue("Publisher", Name);
            k.SetValue("InstallLocation", Dir);
            k.SetValue("DisplayIcon", Path.Combine(Dir, @"app\assets\logo.ico"));
            k.SetValue("UninstallString", "\"" + remover + "\" /uninstall");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            k.SetValue("EstimatedSize", (int)((size + new FileInfo(remover).Length) / 1024), RegistryValueKind.DWord);
        }
    }

    /// <summary>What an icon opens: null if there is no icon, true if it opens this copy.</summary>
    static bool? Opens(string icon)
    {
        if (!File.Exists(icon)) return null;
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string what = (string)shell.CreateShortcut(icon).Arguments;
        return what.IndexOf(Dir + "\\", StringComparison.OrdinalIgnoreCase) >= 0;
    }

    /// <summary>Make the icon. An icon that opens a different copy of the app is left alone, and false is returned.</summary>
    static bool Link(string folder)
    {
        string icon = Path.Combine(folder, Name + ".lnk");
        if (Opens(icon) == false) return false;
        Directory.CreateDirectory(folder);
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link = shell.CreateShortcut(icon);
        link.TargetPath = Path.Combine(Dir, "pythonw.exe");
        link.Arguments = "\"" + Path.Combine(Dir, @"app\assistant.pyw") + "\"";
        link.WorkingDirectory = Path.Combine(Dir, "app");
        link.IconLocation = Path.Combine(Dir, @"app\assets\logo.ico") + ",0";
        link.Description = "Reminders and shopping searches";
        link.Save();
        return true;
    }

    public static void Open()
    {
        ProcessStartInfo start = new ProcessStartInfo(Path.Combine(Dir, "pythonw.exe"), "\"" + Path.Combine(Dir, @"app\assistant.pyw") + "\"");
        start.WorkingDirectory = Path.Combine(Dir, "app");
        start.UseShellExecute = false;
        Process.Start(start);
    }

    // ----- removing -----

    static int Remove(bool deleteData)
    {
        if (!Ours(Dir)) throw new Stop("My Assistant is not installed in " + Dir + ".");
        string data = Data();
        if (!silent)
        {
            if (MessageBox.Show("Remove My Assistant from this computer?", Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return 1;
            deleteData = Directory.Exists(data) && MessageBox.Show(
                "Also delete your saved tasks, searches and email settings?\n\nChoose No to keep them in case you install it again.",
                Name, MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes;
        }
        CloseOpenCopy();
        foreach (string folder in new string[] { desktop, startMenu, startup })
        {
            string icon = Path.Combine(folder, Name + ".lnk");
            if (Opens(icon) == true) File.Delete(icon);
        }
        foreach (string part in Parts) Wipe(Path.Combine(Dir, part));
        string me = Path.GetFullPath(Application.ExecutablePath), remover = Path.Combine(Dir, "Uninstall.exe");
        foreach (string f in Directory.GetFiles(Dir))
            if (!string.Equals(f, me, StringComparison.OrdinalIgnoreCase))
            {
                string one = f;
                Busy(delegate { File.Delete(one); });
            }
        Registry.CurrentUser.DeleteSubKeyTree(Key, false);
        if (deleteData) Wipe(data);
        // This program cannot delete itself while it runs, so that happens a moment after it ends.
        ProcessStartInfo later = new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 3 >nul & del /q \"" + remover + "\" & rmdir \"" + Dir + "\"");
        later.CreateNoWindow = true;
        later.UseShellExecute = false;
        later.WorkingDirectory = Environment.SystemDirectory;
        Process.Start(later);
        Say("My Assistant was removed." + (!deleteData && Directory.Exists(data) ? "\n\nYour saved tasks were kept in:\n" + data : ""), false);
        return 0;
    }
}

class Window : Form
{
    readonly Label words = new Label();
    readonly ProgressBar bar = new ProgressBar();
    readonly Button go = new Button(), close = new Button();
    readonly BackgroundWorker worker = new BackgroundWorker();
    bool done;

    public Window()
    {
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "My Assistant Setup";
        Font = new Font("Segoe UI", 10F);
        BackColor = Color.FromArgb(243, 246, 244);
        ForeColor = Color.FromArgb(29, 42, 37);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(520, 320);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);

        Panel top = new Panel();
        top.BackColor = Color.FromArgb(23, 61, 49);
        top.SetBounds(0, 0, 520, 84);
        PictureBox logo = new PictureBox();
        logo.Image = new Icon(Icon, 48, 48).ToBitmap();
        logo.SizeMode = PictureBoxSizeMode.Zoom;
        logo.SetBounds(24, 18, 48, 48);
        Label title = new Label();
        title.Text = Setup.Name;
        title.Font = new Font("Segoe UI Semibold", 17F);
        title.ForeColor = Color.White;
        title.SetBounds(84, 22, 400, 40);
        top.Controls.Add(logo);
        top.Controls.Add(title);

        bool update = Setup.Installed() != null;
        words.Text = (update ? "My Assistant is already on this computer. This updates it and keeps your saved tasks and searches."
                             : "Reminders, shopping searches, saved messages, price alerts and a customer inbox.")
                     + "\n\nIt installs for you only, so no administrator password is needed. Everything it needs is included.";
        words.SetBounds(24, 104, 472, 120);
        bar.SetBounds(24, 232, 472, 14);
        bar.Visible = false;
        go.Text = update ? "Update" : "Install";
        go.SetBounds(336, 266, 160, 36);
        go.BackColor = Color.FromArgb(31, 111, 84);
        go.ForeColor = Color.White;
        go.FlatStyle = FlatStyle.Flat;
        go.FlatAppearance.BorderSize = 0;
        go.Font = new Font("Segoe UI Semibold", 10F);
        go.Click += delegate { if (done) { Setup.Open(); Close(); } else Begin(); };
        close.Text = "Cancel";
        close.SetBounds(226, 266, 100, 36);
        close.BackColor = Color.White;
        close.FlatStyle = FlatStyle.Flat;
        close.FlatAppearance.BorderColor = Color.FromArgb(195, 206, 201);
        close.Click += delegate { Close(); };
        AcceptButton = go;
        CancelButton = close;
        Controls.AddRange(new Control[] { top, words, bar, go, close });
        ResumeLayout(false);
        PerformAutoScale();

        worker.WorkerReportsProgress = true;
        worker.DoWork += delegate { Setup.Install(delegate(int percent) { worker.ReportProgress(percent); }); };
        worker.ProgressChanged += delegate(object s, ProgressChangedEventArgs e) { bar.Value = Math.Min(100, e.ProgressPercentage); };
        worker.RunWorkerCompleted += delegate(object s, RunWorkerCompletedEventArgs e)
        {
            if (e.Error == null)
            {
                Finished();
                return;
            }
            Setup.Say(e.Error is Stop ? e.Error.Message : "Setup could not finish.\n\n" + e.Error.Message, true);
            go.Enabled = close.Enabled = true;
            bar.Visible = false;
        };
    }

    void Begin()
    {
        go.Enabled = close.Enabled = false;
        bar.Value = 0;
        bar.Visible = true;
        worker.RunWorkerAsync();
    }

    void Finished()
    {
        done = true;
        bar.Visible = false;
        words.Text = "My Assistant is installed.\n\n" + (Setup.KeptIcon
            ? "This computer already had a My Assistant icon on the desktop that opens another copy, so that icon was left as it is. "
              + "You will find the new copy in the Start menu."
            : "Open it any time from the icon on your desktop or from the Start menu.")
            + "\n\nTo remove it later, use Installed apps in Windows Settings.";
        go.Text = "Open My Assistant";
        close.Text = "Close";
        go.Enabled = close.Enabled = true;
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (worker.IsBusy) e.Cancel = true;  // never stop half way
        base.OnFormClosing(e);
    }

    /// <summary>Save pictures of the first and last screens without showing the window.</summary>
    public void Pictures(string file)
    {
        Opacity = 0;
        ShowInTaskbar = false;
        Show();
        foreach (string name in new string[] { file, file + ".done.png" })
        {
            Application.DoEvents();
            using (Bitmap picture = new Bitmap(Width, Height))
            {
                DrawToBitmap(picture, new Rectangle(0, 0, Width, Height));
                picture.Save(name);
            }
            Finished();
        }
        Close();
    }
}
