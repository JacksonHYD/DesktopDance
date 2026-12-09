using System;
using System.Buffers.Binary;
using System.IO;
using System.Threading;
using NAudio.CoreAudioApi;
using NAudio.Wave;

namespace DesktopDance
{
    internal sealed class NaiwaSound
    {
        const string Resource = "naiwa-laugh.wav";
        static string SoundFile => Path.Combine(AppContext.BaseDirectory, Resource);

        public static bool Available => typeof(NaiwaSound).Assembly.GetManifestResourceInfo(Resource) != null
            || File.Exists(SoundFile);

        readonly Lazy<LaughLoop> loop = new Lazy<LaughLoop>(() => new LaughLoop());
        WasapiOut? player;
        MMDevice? device;
        volatile bool failed;
        public bool Failed => failed;
        public double Speed { set { if (player != null) loop.Value.Speed = value; } }
        public void Seek(double seconds) { if (player != null) loop.Value.Seek(seconds); }

        public void Play(double seconds, double speed)
        {
            failed = false;
            try
            {
                LaughLoop samples = loop.Value;
                samples.Seek(seconds);
                samples.Speed = speed;
                if (player == null)
                {
                    using var devices = new MMDeviceEnumerator();
                    device = devices.GetDefaultAudioEndpoint(DataFlow.Render, Role.Multimedia);
                    // Some desktop streaming tools install a virtual default output with no local sound.
                    if (IsStreamingOutput(device.FriendlyName))
                    {
                        foreach (MMDevice candidate in devices.EnumerateAudioEndPoints(DataFlow.Render, DeviceState.Active))
                        {
                            if (IsStreamingOutput(candidate.FriendlyName)) { candidate.Dispose(); continue; }
                            device.Dispose();
                            device = candidate;
                            break;
                        }
                    }
                    var output = new WasapiOut(device, AudioClientShareMode.Shared, true, 90);
                    player = output;
                    output.PlaybackStopped += (_, e) =>
                    {
                        if (player != output || e.Exception == null) return;
                        failed = true;
                        Log.Write("奶蛙笑声播放中断：" + e.Exception.Message);
                    };
                    output.Init(samples);
                    Log.Write("奶蛙笑声输出：" + device.FriendlyName);
                }
                player.Play();
            }
            catch (Exception ex)
            {
                Stop();
                failed = true;
                Log.Write("奶蛙笑声播放失败：" + ex.Message);
            }
        }

        static bool IsStreamingOutput(string name) => name.Contains("Steam Streaming", StringComparison.OrdinalIgnoreCase)
            || name.Contains("ToDesk", StringComparison.OrdinalIgnoreCase) || name.Contains("贝锐", StringComparison.Ordinal);

        public void Pause() => player?.Pause();

        public void Stop()
        {
            WasapiOut? previous = player;
            player = null;
            try { previous?.Dispose(); }
            catch (Exception ex) { Log.Write("关闭奶蛙笑声失败：" + ex.Message); }
            finally { device?.Dispose(); device = null; }
        }

        sealed class LaughLoop : IWaveProvider
        {
            readonly byte[] pcm;
            readonly int samples;
            double cursor, speed = 1;
            int requestedSample = -1;
            public WaveFormat WaveFormat { get; }
            public double Speed { set => Volatile.Write(ref speed, M.Clamp(value, 0.5, 2)); }

            public LaughLoop()
            {
                using Stream stream = File.Exists(SoundFile) ? File.OpenRead(SoundFile)
                    : typeof(NaiwaSound).Assembly.GetManifestResourceStream(Resource)
                        ?? throw new InvalidDataException("No Laughing Frog soundtrack was found.");
                using var wav = new WaveFileReader(stream);
                WaveFormat = wav.WaveFormat;
                if (WaveFormat.Encoding != WaveFormatEncoding.Pcm || WaveFormat.Channels != 1 || WaveFormat.BitsPerSample != 16)
                    throw new InvalidDataException("The Laughing Frog soundtrack must be 16-bit mono PCM.");
                pcm = new byte[checked((int)wav.Length)];
                wav.ReadExactly(pcm, 0, pcm.Length);
                samples = pcm.Length / 2;
                if (samples < 2 || Math.Abs((double)samples / WaveFormat.SampleRate - NaiwaOutline.Clip.Beats / 2) > 0.01)
                    throw new InvalidDataException("The Laughing Frog soundtrack does not match the movement duration.");
            }

            public void Seek(double seconds)
            {
                int sample = (int)(seconds * WaveFormat.SampleRate) % samples;
                Interlocked.Exchange(ref requestedSample, sample < 0 ? sample + samples : sample);
            }

            public int Read(byte[] buffer, int offset, int count)
            {
                int seek = Interlocked.Exchange(ref requestedSample, -1);
                if (seek >= 0) cursor = seek;
                double rate = Volatile.Read(ref speed);
                int bytes = count - count % 2;
                for (int i = 0; i < bytes; i += 2)
                {
                    int index = (int)cursor;
                    short a = BinaryPrimitives.ReadInt16LittleEndian(pcm.AsSpan(index * 2, 2));
                    short b = BinaryPrimitives.ReadInt16LittleEndian(pcm.AsSpan(((index + 1) % samples) * 2, 2));
                    short sample = (short)M.Lerp(a, b, cursor - index);
                    BinaryPrimitives.WriteInt16LittleEndian(buffer.AsSpan(offset + i, 2), sample);
                    cursor += rate;
                    if (cursor >= samples) cursor -= samples;
                }
                return bytes;
            }
        }
    }
}
