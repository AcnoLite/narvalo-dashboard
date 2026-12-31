using System.Diagnostics;
using System.Net.Http;

namespace NarvaloApp;

internal static class Program
{
    [STAThread]
    static void Main()
    {
        ApplicationConfiguration.Initialize();
        string baseDir = AppContext.BaseDirectory;
        string serverExe = Path.Combine(baseDir, "server", "NarvaloServer.exe");
        Process server = null;
        if (!Healthy())
        {
            if (!File.Exists(serverExe))
            {
                MessageBox.Show("Le composant serveur est introuvable :\n" + serverExe, "Narvalo Dashboard", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            var psi = new ProcessStartInfo(serverExe)
            {
                WorkingDirectory = Path.GetDirectoryName(serverExe),
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            psi.Environment["NARVALO_EMBED"] = "1";
            server = Process.Start(psi);
            var end = DateTime.UtcNow.AddSeconds(75);
            while (DateTime.UtcNow < end && !Healthy()) Thread.Sleep(400);
            if (server.HasExited || !Healthy())
            {
                MessageBox.Show("Le serveur local n'a pas démarré (port 8765 occupé ?).\nConsultez le journal data/app.log du dossier de l'application.", "Narvalo Dashboard", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
        }
        try
        {
            Application.Run(new MainForm(server));
        }
        finally
        {
            if (server != null && !server.HasExited)
            {
                try { server.Kill(true); } catch { }
            }
        }
    }

    static bool Healthy()
    {
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
            var r = http.GetAsync("http://127.0.0.1:8765/api/health").GetAwaiter().GetResult();
            return r.IsSuccessStatusCode;
        }
        catch { return false; }
    }
}
