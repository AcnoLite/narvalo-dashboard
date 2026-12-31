using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;

namespace NarvaloApp;

internal static class Program
{
    [STAThread]
    static void Main()
    {
        ApplicationConfiguration.Initialize();
        string baseDir = AppContext.BaseDirectory;
        string serverExe = Path.Combine(baseDir, "server", "NarvaloServer.exe");
        int port = 8765;
        while (port < 8800 && !PortFree(port)) port++;
        Process server = null;
        if (!Healthy(port))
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
                Arguments = "--port " + port,
            };
            psi.Environment["NARVALO_EMBED"] = "1";
            server = Process.Start(psi);
            var end = DateTime.UtcNow.AddSeconds(75);
            while (DateTime.UtcNow < end && !Healthy(port)) Thread.Sleep(400);
            if (server.HasExited || !Healthy(port))
            {
                MessageBox.Show("Le serveur local n'a pas démarré (port occupé ?).\nConsultez le journal data/app.log du dossier de l'application.", "Narvalo Dashboard", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
        }
        try
        {
            Application.Run(new MainForm(server, port));
        }
        finally
        {
            if (server != null && !server.HasExited)
            {
                try { server.Kill(true); } catch { }
            }
        }
    }

    static bool PortFree(int port)
    {
        try
        {
            var l = new TcpListener(IPAddress.Loopback, port);
            l.Start(); l.Stop();
            return true;
        }
        catch { return false; }
    }

    static bool Healthy(int port)
    {
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(3) };
            var r = http.GetAsync($"http://127.0.0.1:{port}/api/health").GetAwaiter().GetResult();
            return r.IsSuccessStatusCode;
        }
        catch { return false; }
    }
}
