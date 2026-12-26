# A lossy, delaying UDP relay between a joining game and the host, to see what the game's real transport does with a lost packet
# (tools/qa/relay.py starts and stops it and reads its log). It listens on one of this PC's own addresses; nothing is installed.
#   relay.ps1 -Ctl <file> -Log <file> -Addr <the host's address> [-Port 5298] [-HostPort 5198] [-MaxSecs 900]
# Ctl, read every 100 ms: "key=value" words. delay, jitter (ms, one way, order kept), loss (% of all packets, both ways), up / down (% of
#   the client's / the host's packets, in place of loss), lone (every that many ms one new data packet of the client's is dropped),
#   lonedown (the same for the host's), hole=1 (nothing passes), seed (once), quit=1.
# Log, one line per packet: ms (QueryPerformanceCounter, the clock of T2MPFix_tel.csv), U|D (client to host | host to client),
#   pass|lost|lone|hole, ms at which it was sent on (-1), bytes, the packet in hex (the first 96 bytes).
param([string]$Ctl, [string]$Log, [string]$Addr, [int]$Port = 5298, [int]$HostPort = 5198, [int]$MaxSecs = 900)
Add-Type -TypeDefinition @"
using System; using System.Collections.Generic; using System.Diagnostics; using System.IO; using System.Net; using System.Net.Sockets;
using System.Runtime.InteropServices; using System.Text; using System.Globalization;
public class Relay {
 [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint ms);
 [DllImport("winmm.dll")] static extern uint timeEndPeriod(uint ms);
 static double Now() { return Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency; }
 class Pkt { public double at, due; public byte[] b; public Peer p; public bool up; }
 class Peer { public EndPoint client; public Socket s; public double lastUp, lastDown; }
 static Dictionary<string, double> cfg = new Dictionary<string, double>();
 static double C(string k, double d) { double v; return cfg.TryGetValue(k, out v) ? v : d; }
 static void ReadCtl(string path) {
  try {
   var n = new Dictionary<string, double>();
   foreach (string w in File.ReadAllText(path).Split(new[] {' ', '\n', '\r', '\t'}, StringSplitOptions.RemoveEmptyEntries)) {
    int i = w.IndexOf('='); if (i > 0) n[w.Substring(0, i)] = double.Parse(w.Substring(i + 1), CultureInfo.InvariantCulture); }
   cfg = n;
  } catch (IOException) {} catch (UnauthorizedAccessException) {} catch (FormatException) {}      // being replaced: next time
 }
 static Socket Udp(IPEndPoint ep) {
  var s = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
  s.IOControl(unchecked((int)0x9800000C), new byte[4], null);   // SIO_UDP_CONNRESET off: no error for a peer that is gone
  s.Bind(ep); return s;
 }
 static string F(double t) { return t.ToString("0.000", CultureInfo.InvariantCulture); }
 public static void Run(string ctl, string log, string addr, int port, int hostPort, int maxSecs) {
  ReadCtl(ctl);
  var rnd = new Random((int)C("seed", 1));
  var host = new IPEndPoint(IPAddress.Parse(addr), hostPort);
  var front = Udp(new IPEndPoint(IPAddress.Parse(addr), port));
  var peers = new Dictionary<string, Peer>();
  var up = new Queue<Pkt>(); var down = new Queue<Pkt>();      // order kept, so each direction's queue is in due order
  var buf = new byte[65536];
  double t0 = Now(), nextCtl = 0, nextLone = 0, nextLoneDown = 0, nextFlush = 0;
  timeBeginPeriod(1);
  using (var w = new StreamWriter(new FileStream(log, FileMode.Create, FileAccess.Write, FileShare.ReadWrite))) {
   w.WriteLine("# relay port " + port + " -> " + hostPort); w.Flush();
   while (Now() - t0 < maxSecs * 1000.0) {
    double t = Now();
    if (t >= nextCtl) {
     string was = string.Join(" ", cfg); ReadCtl(ctl); nextCtl = t + 100;
     if (string.Join(" ", cfg) != was) w.WriteLine("# ctl " + F(t) + " " + string.Join(" ", cfg));
     if (C("quit", 0) > 0) break; }
    if (t >= nextFlush) { w.Flush(); nextFlush = t + 1000; }
    var read = new List<Socket> { front }; foreach (var p in peers.Values) read.Add(p.s);
    Socket.Select(read, null, null, 1000);                      // us
    foreach (var s in read) {
     while (s.Available > 0) {
      EndPoint from = new IPEndPoint(IPAddress.Any, 0);
      int n; try { n = s.ReceiveFrom(buf, ref from); } catch (SocketException) { break; }
      t = Now();
      bool isUp = s == front; Peer p = null;
      if (isUp) {
       if (!peers.TryGetValue(from.ToString(), out p)) {
        p = new Peer { client = from, s = Udp(new IPEndPoint(IPAddress.Parse(addr), 0)) }; peers[from.ToString()] = p;
        w.WriteLine("# client port " + ((IPEndPoint)from).Port + " -> " + ((IPEndPoint)p.s.LocalEndPoint).Port); }
      } else foreach (var q in peers.Values) if (q.s == s) p = q;
      var b = new byte[n]; Array.Copy(buf, b, n);
      double delay = C("delay", 0), jitter = C("jitter", 0), loss = C(isUp ? "up" : "down", C("loss", 0));
      double r = rnd.NextDouble() * 100, j = (rnd.NextDouble() * 2 - 1) * jitter, lone = C(isUp ? "lone" : "lonedown", 0);
      // a new data packet with something in it: DN_PACKET_COMMAND_DATA, no retry, more than an empty keep-alive
      bool data = n > 12 && (b[0] & 1) != 0 && (b[1] & 1) == 0;
      string what = "pass";
      if (C("hole", 0) > 0) what = "hole";
      else if (r < loss) what = "lost";
      else if (lone > 0 && data && t >= (isUp ? nextLone : nextLoneDown)) {
       what = "lone"; if (isUp) nextLone = t + lone; else nextLoneDown = t + lone; }
      double due = -1;
      if (what == "pass") {
       due = Math.Max(t + Math.Max(0, delay + j), isUp ? p.lastUp : p.lastDown);
       if (isUp) p.lastUp = due; else p.lastDown = due;
       (isUp ? up : down).Enqueue(new Pkt { at = t, due = due, b = b, p = p, up = isUp });
      }
      var h = new StringBuilder(); for (int i = 0; i < n && i < 96; i++) h.Append(b[i].ToString("x2"));
      w.WriteLine(F(t) + "," + (isUp ? "U" : "D") + "," + what + "," + (due < 0 ? "-1" : F(due)) + "," + n + "," + h);
     }
    }
    t = Now();
    foreach (var q in new[] { up, down })
     while (q.Count > 0 && q.Peek().due <= t) {
      var k = q.Dequeue();
      try { if (k.up) k.p.s.SendTo(k.b, host); else front.SendTo(k.b, k.p.client); } catch (SocketException e) { w.WriteLine("# send: " + e.SocketErrorCode); }
     }
   }
   w.WriteLine("# end"); }
  timeEndPeriod(1);
  front.Close(); foreach (var p in peers.Values) p.s.Close();
 }
}
"@
[Relay]::Run($Ctl, $Log, $Addr, $Port, $HostPort, $MaxSecs)
