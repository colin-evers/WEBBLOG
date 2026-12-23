#region Using declarations
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.ComponentModel.DataAnnotations;
using System.Linq;
using System.Windows.Media;
using System.Xml.Serialization;
using NinjaTrader.Cbi;
using NinjaTrader.Core.FloatingPoint;
using NinjaTrader.Data;
using NinjaTrader.Gui;
using NinjaTrader.Gui.Chart;
using NinjaTrader.Gui.Tools;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.DrawingTools;
#endregion

// ============================================================================
// UniRenkoTrafficLightVTurn — NinjaTrader 8 Indicator
// Built for MNQ / MES / MYM UniRenko workspaces (20U T20R96O48, 40U T40R192O96,
// 80U T80R384O192). Zero external indicator dependencies.
//
// Two integrated modules:
//   1. STICKY CONGESTION "RED LIGHT" DETECTOR (0-100 Chop Score)
//      Combines UniRenko Efficiency Ratio, brick flip density, EMA(13..89)
//      ribbon compression + EMA21 whipsaws, swing overlap, and bar stall time.
//      Fires 3-5 swings earlier than multi-swing FIFO congestion boxes.
//
//   2. CLEAN V-SHAPE REVERSAL "ARMED -> TRIGGER" PRECURSOR
//      Stage 1 (V-ARMED): Extended directional stretch away from a fanned EMA
//      ribbon + >= 2 of 3 exhaustion clues (Volume Climax, Delta Absorption,
//      Zero-Lag MACD(7,28,7) divergence/hook) while NOT in Red-Light chop.
//      Stage 2 (V-TURN): First UniRenko reversal brick closes with opposing
//      bar Delta confirmation and fast velocity (not a sluggish stall bar).
// ============================================================================

namespace NinjaTrader.NinjaScript.Indicators
{
    public enum TrafficLightHudCorner
    {
        UpperRight,
        UpperLeft,
        LowerLeft,
        LowerRight
    }

    public class UniRenkoTrafficLightVTurn : Indicator
    {
        #region Private Fields
        private EMA ema13, ema21, ema34, ema55, ema89, ema200;
        private EMA zlFast1, zlFast2, zlSlow1, zlSlow2, zlSig1, zlSig2;
        private SMA volSma;

        private Series<double> zlemaMacd;
        private Series<double> zlemaSignal;
        private Series<double> zlemaHist;
        private Series<double> barDelta;
        private Series<double> barDurationSec;
        private Series<double> chopScore;
        private Series<int> regimeState; // 0 = Green, 1 = Amber, 2 = Red

        // Native Session VWAP + Volume-Profile POC ("Gravity Glue" magnet tracker)
        private double sessPV;
        private double sessVol;
        private double curSessionVwap;
        private readonly Dictionary<int, double> sessVolByBin = new Dictionary<int, double>();
        private double curSessionPoc;
        private double sessPocMaxVol;
        private bool prevBarWasFirstOfSession;

        // Swing tracking (recent completed UniRenko runs)
        private readonly List<SwingLeg> recentSwings = new List<SwingLeg>();
        private int curRunDir; // +1 up, -1 down
        private int curRunCount;
        private double curRunHigh;
        private double curRunLow;

        // V-Reversal Arming State Machine
        private int armedDir;          // +1 = Armed for V-Bottom (Long), -1 = Armed for V-Top (Short), 0 = None
        private int armedBarIdx;       // Bar index where arming occurred
        private int lastVTurnDir;      // +1 = V-LONG, -1 = V-SHORT, 0 = None
        private int lastVTurnBarIdx;   // Bar index of last triggered V-Turn
        private double lastVTurnPrice; // Close price of last triggered V-Turn

        // Real-time tick delta tracker (zero external OrderFlow+ dependency)
        private double rtDelta;
        private double rtPrevVol;
        private double rtPrevPrice;
        private int rtLastSign;
        private DateTime rtBarStartTime;
        private int lastEvaluatedBar;

        // Cached frozen WPF brushes
        private Brush redWashBrush;
        private Brush amberWashBrush;
        private Brush hudTextBrush;
        #endregion

        private struct SwingLeg
        {
            public int Direction;
            public int BarCount;
            public double High;
            public double Low;
            public double Amplitude => Math.Max(0.0, High - Low);
        }

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Description = "Early Sticky-Congestion Traffic Light (Red/Amber/Green) + 2-Stage Clean V-Shape Reversal Precursor tuned for UniRenko futures charts.";
                Name = "UniRenkoTrafficLightVTurn";
                Calculate = Calculate.OnEachTick;
                IsOverlay = true;
                DisplayInDataBox = true;
                DrawOnPricePanel = true;
                DrawHorizontalGridLines = false;
                DrawVerticalGridLines = false;
                PaintPriceMarkers = false;
                ScaleJustification = ScaleJustification.Right;
                IsSuspendedWhileInactive = true;

                // --- Congestion / Red Light Parameters ---
                LookbackBars = 14;
                EfficiencyRedThreshold = 0.28;
                MinFlipsForChop = 3;
                RibbonCompressBricks = 6.0;
                Ema21CrossesForChop = 3;
                SwingOverlapThreshold = 0.65;
                SlowBarMultiplier = 2.0;
                EnableGlueFilter = true;
                MagnetClusterBricks = 5.0;
                RedScoreOn = 65;
                RedScoreOff = 55;
                AmberScoreOn = 40;
                BreakoutBricksToClearRed = 4;

                // --- V-Shape Precursor Parameters ---
                EnableVTurnSignals = true;
                MinImpulseBricks = 6;
                StretchFromEma21Bricks = 4.0;
                ClimaxVolMultiplier = 1.8;
                VolAvgPeriod = 9;
                ArmWindowBars = 3;
                MaxTurnDurationMult = 3.0;
                MinPrecursorsRequired = 2;

                // --- Visuals & Alerts ---
                ShowHudBadge = true;
                HudPosition = TrafficLightHudCorner.UpperRight;
                ShowArmedDiamonds = false;
                ShowBarSignalLabels = false;
                ShowRedBackgroundWash = true;
                ShowAmberBackgroundWash = false;
                WashOpacity = 18;
                EnableSoundAlerts = false;
                AlertSoundFile = @"C:\Program Files\NinjaTrader 8\sounds\Alert1.wav";

                RedLightColor = Brushes.Crimson;
                AmberLightColor = Brushes.DarkOrange;
                GreenLightColor = Brushes.LimeGreen;
                ArmedDotColor = Brushes.Gold;
                VLongArrowColor = Brushes.Lime;
                VShortArrowColor = Brushes.OrangeRed;

                // Exposed transparent plots for Strategy / Market Analyzer / Data Box
                AddPlot(Brushes.Transparent, "Regime");    // 0=Green, 1=Amber, 2=Red
                AddPlot(Brushes.Transparent, "ChopScore"); // 0..100
                AddPlot(Brushes.Transparent, "VSignal");   // +1 ArmL, +2 VLong, -1 ArmS, -2 VShort
            }
            else if (State == State.Configure)
            {
                // Nothing extra required — works directly on host UniRenko chart
            }
            else if (State == State.DataLoaded)
            {
                ema13 = EMA(13);
                ema21 = EMA(21);
                ema34 = EMA(34);
                ema55 = EMA(55);
                ema89 = EMA(89);
                ema200 = EMA(200);

                // Zero-Lag MACD (7, 28, 7) matching Panel 1 MACDZeroLagColors
                zlFast1 = EMA(Close, 7);
                zlFast2 = EMA(zlFast1, 7);
                zlSlow1 = EMA(Close, 28);
                zlSlow2 = EMA(zlSlow1, 28);

                zlemaMacd = new Series<double>(this);
                zlemaSignal = new Series<double>(this);
                zlemaHist = new Series<double>(this);

                zlSig1 = EMA(zlemaMacd, 7);
                zlSig2 = EMA(zlSig1, 7);

                volSma = SMA(Volume, Math.Max(2, VolAvgPeriod));

                barDelta = new Series<double>(this);
                barDurationSec = new Series<double>(this);
                chopScore = new Series<double>(this);
                regimeState = new Series<int>(this);

                recentSwings.Clear();
                sessVolByBin.Clear();
                sessPV = 0;
                sessVol = 0;
                curSessionVwap = 0;
                curSessionPoc = 0;
                sessPocMaxVol = 0;
                prevBarWasFirstOfSession = true;
                curRunDir = 0;
                curRunCount = 0;
                curRunHigh = 0;
                curRunLow = 0;
                armedDir = 0;
                armedBarIdx = -999;
                lastVTurnDir = 0;
                lastVTurnBarIdx = -999;
                lastVTurnPrice = 0;
                rtDelta = 0;
                rtPrevVol = 0;
                rtPrevPrice = 0;
                rtLastSign = 1;
                rtBarStartTime = DateTime.MinValue;
                lastEvaluatedBar = -1;

                BuildFrozenBrushes();
            }
        }

        private void BuildFrozenBrushes()
        {
            byte alpha = (byte)Math.Max(5, Math.Min(90, (int)Math.Round(WashOpacity * 2.55)));
            redWashBrush = MakeAlphaBrush(RedLightColor, alpha);
            amberWashBrush = MakeAlphaBrush(AmberLightColor, (byte)Math.Max(4, alpha - 5));
            hudTextBrush = Brushes.White;
        }

        private static Brush MakeAlphaBrush(Brush source, byte alpha)
        {
            Color c = Colors.Crimson;
            if (source is SolidColorBrush scb)
                c = scb.Color;
            var b = new SolidColorBrush(Color.FromArgb(alpha, c.R, c.G, c.B));
            b.Freeze();
            return b;
        }

        protected override void OnBarUpdate()
        {
            // Always update Zero-Lag MACD(7,28,7) from Bar 0 so signal EMA never sees unset slots
            double zf = 2.0 * zlFast1[0] - zlFast2[0];
            double zs = 2.0 * zlSlow1[0] - zlSlow2[0];
            zlemaMacd[0] = zf - zs;
            double zsig = 2.0 * zlSig1[0] - zlSig2[0];
            zlemaSignal[0] = zsig;
            zlemaHist[0] = zlemaMacd[0] - zlemaSignal[0];

            if (CurrentBar < 2)
            {
                barDelta[0] = 0;
                barDurationSec[0] = 10.0;
                chopScore[0] = 0;
                regimeState[0] = 0;
                return;
            }

            if (State == State.Historical)
            {
                // Historical bar delta approximation via Close Location Value (captures wick absorption)
                barDelta[0] = EstimateHistoricalBarDelta(0);
                barDurationSec[0] = Math.Max(0.25, (Time[0] - Time[1]).TotalSeconds);
                EvaluateClosedBar(0, CurrentBar, Bars.IsFirstBarOfSession);
                lastEvaluatedBar = CurrentBar;
                prevBarWasFirstOfSession = false;
                return;
            }

            // --- Realtime / Market Replay Tick Handling ---
            if (IsFirstTickOfBar || rtBarStartTime == DateTime.MinValue)
            {
                // Finalize the bar that just closed (barsAgo = 1) exactly once
                int closedBarIndex = CurrentBar - 1;
                if (IsFirstTickOfBar && closedBarIndex > lastEvaluatedBar)
                {
                    barDelta[1] = rtBarStartTime > DateTime.MinValue ? rtDelta : EstimateHistoricalBarDelta(1);
                    double dur = rtBarStartTime > DateTime.MinValue
                        ? (Time[0] - rtBarStartTime).TotalSeconds
                        : (Time[1] - Time[2]).TotalSeconds;
                    barDurationSec[1] = Math.Max(0.25, dur);

                    EvaluateClosedBar(1, closedBarIndex, prevBarWasFirstOfSession);
                    lastEvaluatedBar = closedBarIndex;
                }

                // Reset tick delta trackers cleanly for forming bar 0
                prevBarWasFirstOfSession = Bars.IsFirstBarOfSession;
                rtDelta = 0.0;
                rtPrevVol = Volume[0];
                rtPrevPrice = Close[0];
                rtLastSign = Close[0] >= Open[0] ? 1 : -1;
                rtBarStartTime = Time[0];
            }
            else
            {
                double dVol = Math.Max(0.0, Volume[0] - rtPrevVol);
                if (dVol > 0)
                {
                    if (Close[0] > rtPrevPrice)
                        rtLastSign = 1;
                    else if (Close[0] < rtPrevPrice)
                        rtLastSign = -1;

                    rtDelta += rtLastSign * dVol;
                }
                rtPrevVol = Volume[0];
                rtPrevPrice = Close[0];
            }

            barDelta[0] = rtDelta;
            // Carry forward last closed regime on forming bar so HUD stays steady without flicker
            if (CurrentBar > 95)
            {
                Values[0][0] = regimeState[1];
                Values[1][0] = chopScore[1];
                Values[2][0] = 0;
            }
        }

        private double EstimateHistoricalBarDelta(int b)
        {
            double rng = High[b] - Low[b];
            double vol = Volume[b];
            if (vol <= 0)
                return 0;
            if (rng <= TickSize * 0.1)
                return (Close[b] >= Open[b] ? 1.0 : -1.0) * vol;

            // Close Location Value in [-1, +1]: captures buying absorption in long lower wicks
            double clv = ((Close[b] - Low[b]) - (High[b] - Close[b])) / rng;
            return clv * vol;
        }

        private double EstimateBrickStepPts(int b)
        {
            // Auto-detect UniRenko trend brick step across 20U (5pt), 40U (10pt), 80U (20pt), MES, MYM
            var steps = new List<double>(25);
            int maxScan = Math.Min(35, CurrentBar - b - 2);
            for (int i = b; i < b + maxScan; i++)
            {
                bool curUp = Close[i] >= Open[i];
                bool prevUp = Close[i + 1] >= Open[i + 1];
                if (curUp == prevUp)
                {
                    double step = Math.Abs(Close[i] - Close[i + 1]);
                    if (step > TickSize * 0.5)
                        steps.Add(step);
                }
            }
            if (steps.Count >= 3)
            {
                steps.Sort();
                return steps[steps.Count / 2];
            }
            return Math.Max(TickSize * 4.0, BarsPeriod.Value * TickSize);
        }

        private double GetMedianBarDuration(int b, int window)
        {
            int count = Math.Min(window, CurrentBar - b - 2);
            if (count < 5)
                return Math.Max(1.0, barDurationSec[b]);

            var vals = new List<double>(count);
            for (int i = b + 1; i <= b + count; i++)
            {
                if (barDurationSec[i] > 0)
                    vals.Add(barDurationSec[i]);
            }
            if (vals.Count == 0)
                return 10.0;
            vals.Sort();
            return Math.Max(0.5, vals[vals.Count / 2]);
        }

        private void UpdateSwingTracker(int b)
        {
            int dir = Close[b] >= Open[b] ? 1 : -1;
            if (curRunDir == 0)
            {
                curRunDir = dir;
                curRunCount = 1;
                curRunHigh = High[b];
                curRunLow = Low[b];
                return;
            }

            if (dir == curRunDir)
            {
                curRunCount++;
                if (High[b] > curRunHigh) curRunHigh = High[b];
                if (Low[b] < curRunLow) curRunLow = Low[b];
            }
            else
            {
                // Archive completed swing leg
                recentSwings.Add(new SwingLeg
                {
                    Direction = curRunDir,
                    BarCount = curRunCount,
                    High = curRunHigh,
                    Low = curRunLow
                });
                if (recentSwings.Count > 6)
                    recentSwings.RemoveAt(0);

                curRunDir = dir;
                curRunCount = 1;
                curRunHigh = High[b];
                curRunLow = Low[b];
            }
        }

        private double ComputeRecentSwingOverlap(out double avgRecentAmp)
        {
            avgRecentAmp = 0;
            if (recentSwings.Count < 2)
                return 0.0;

            SwingLeg s1 = recentSwings[recentSwings.Count - 1];
            SwingLeg s2 = recentSwings[recentSwings.Count - 2];
            avgRecentAmp = 0.5 * (s1.Amplitude + s2.Amplitude);

            double overlapHi = Math.Min(s1.High, s2.High);
            double overlapLo = Math.Max(s1.Low, s2.Low);
            double overlap = Math.Max(0.0, overlapHi - overlapLo);

            double unionHi = Math.Max(s1.High, s2.High);
            double unionLo = Math.Min(s1.Low, s2.Low);
            double union = unionHi - unionLo;

            if (union <= TickSize)
                return 0.0;
            return overlap / union;
        }

        private void UpdateSessionMagnets(int b, bool isSessionStart)
        {
            if (isSessionStart || sessVol <= 0)
            {
                sessPV = 0;
                sessVol = 0;
                sessVolByBin.Clear();
                sessPocMaxVol = 0;
                curSessionVwap = Typical[b];
                curSessionPoc = Typical[b];
            }

            double vol = Math.Max(1.0, Volume[b]);
            double typ = Typical[b];
            sessPV += typ * vol;
            sessVol += vol;
            curSessionVwap = sessPV / sessVol;

            // 4-tick (1.0 pt on MNQ/MES) volume profile bin for fast native Session POC
            double binSize = Math.Max(TickSize, TickSize * 4.0);
            int bin = (int)Math.Round(typ / binSize);
            double newBinVol = vol;
            double existing;
            if (sessVolByBin.TryGetValue(bin, out existing))
                newBinVol += existing;
            sessVolByBin[bin] = newBinVol;

            if (newBinVol >= sessPocMaxVol)
            {
                sessPocMaxVol = newBinVol;
                curSessionPoc = bin * binSize;
            }
        }

        private void EvaluateClosedBar(int b, int absBarIdx, bool isSessionStart)
        {
            UpdateSwingTracker(b);
            UpdateSessionMagnets(b, isSessionStart);

            int minWarmup = Math.Max(92, LookbackBars + 35);
            if (absBarIdx < minWarmup)
            {
                chopScore[b] = 0;
                regimeState[b] = 0;
                Values[0][b] = 0;
                Values[1][b] = 0;
                Values[2][b] = 0;
                return;
            }

            double brickPts = EstimateBrickStepPts(b);
            int lb = Math.Max(6, LookbackBars);

            // ================================================================
            // MODULE 1: STICKY CONGESTION "RED LIGHT" SCORE (0..100)
            // ================================================================
            double score = 0.0;

            // Factor 1: UniRenko Efficiency Ratio (+30 max)
            double netMove = Math.Abs(Close[b] - Close[b + lb]);
            double grossPath = 0.0;
            int flips = 0;
            for (int i = b; i < b + lb; i++)
            {
                grossPath += Math.Abs(Close[i] - Close[i + 1]);
                bool dCur = Close[i] >= Open[i];
                bool dPrev = Close[i + 1] >= Open[i + 1];
                if (dCur != dPrev)
                    flips++;
            }
            double er = grossPath > TickSize ? (netMove / grossPath) : 0.0;
            if (er < EfficiencyRedThreshold)
                score += 30.0;
            else if (er < EfficiencyRedThreshold + 0.10)
                score += 15.0;

            // Factor 2: Bar-Direction Flip Density (+25 max)
            if (flips >= MinFlipsForChop)
                score += 25.0;
            else if (flips >= Math.Max(2, MinFlipsForChop - 1))
                score += 10.0;

            // Factor 3: EMA(13..89) Ribbon Compression + EMA21 Whipsaws (+25 max)
            double e13 = ema13[b];
            double e21 = ema21[b];
            double e34 = ema34[b];
            double e55 = ema55[b];
            double e89 = ema89[b];
            double ribMax = Math.Max(e13, Math.Max(e21, Math.Max(e34, Math.Max(e55, e89))));
            double ribMin = Math.Min(e13, Math.Min(e21, Math.Min(e34, Math.Min(e55, e89))));
            double ribSpread = ribMax - ribMin;
            double compressLimit = RibbonCompressBricks * brickPts;

            int ema21Crosses = 0;
            for (int i = b; i < b + lb; i++)
            {
                bool aboveCur = Close[i] >= ema21[i];
                bool abovePrev = Close[i + 1] >= ema21[i + 1];
                if (aboveCur != abovePrev)
                    ema21Crosses++;
            }

            if (ribSpread <= compressLimit)
                score += 15.0;
            else if (ribSpread <= compressLimit * 1.25)
                score += 7.0;

            if (ema21Crosses >= Ema21CrossesForChop)
                score += 10.0;

            // Factor 4: Tight Overlapping Swings OR Slowing "Glue" Bar Duration (+20 max)
            double avgSwingAmp;
            double overlap = ComputeRecentSwingOverlap(out avgSwingAmp);
            double medDur = GetMedianBarDuration(b, 30);
            double recent3Dur = (barDurationSec[b] + barDurationSec[b + 1] + barDurationSec[b + 2]) / 3.0;

            double f4 = 0.0;
            if (overlap >= SwingOverlapThreshold && avgSwingAmp <= Math.Max(brickPts * 7.0, compressLimit * 1.15))
                f4 += 20.0;
            if (recent3Dur >= medDur * SlowBarMultiplier && er < 0.42)
                f4 += 15.0;
            score += Math.Min(20.0, f4);

            // Factor 5: "Gravity Glue" Magnet Cluster (Session VWAP + Session POC + EMA 200) (+20 max)
            int glueCount = 0;
            string glueLabel = "";
            if (EnableGlueFilter && sessVol > 0)
            {
                double glueRadius = Math.Max(brickPts * 2.0, MagnetClusterBricks * brickPts);
                var hitPrices = new List<double>(3);
                var hitNames = new List<string>(3);

                if (Math.Abs(Close[b] - curSessionVwap) <= glueRadius)
                {
                    hitPrices.Add(curSessionVwap);
                    hitNames.Add("VWAP");
                }
                if (Math.Abs(Close[b] - curSessionPoc) <= glueRadius)
                {
                    hitPrices.Add(curSessionPoc);
                    hitNames.Add("POC");
                }
                if (absBarIdx >= 200 && Math.Abs(Close[b] - ema200[b]) <= glueRadius)
                {
                    hitPrices.Add(ema200[b]);
                    hitNames.Add("200");
                }

                if (hitPrices.Count >= 2)
                {
                    double mSpread = hitPrices.Max() - hitPrices.Min();
                    if (mSpread <= glueRadius * 1.45)
                    {
                        glueCount = hitPrices.Count;
                        glueLabel = string.Join("+", hitNames);
                        score += (glueCount >= 3) ? 20.0 : 10.0;
                    }
                }
            }

            score = Math.Min(100.0, Math.Round(score, 0));
            chopScore[b] = score;

            // Apply Hysteresis + Clean Breakout Override
            int prevRegime = regimeState[b + 1];
            int newRegime;
            if (curRunCount >= BreakoutBricksToClearRed && er >= 0.45)
            {
                // Clean directional breakout clears RED immediately
                newRegime = score >= AmberScoreOn ? 1 : 0;
            }
            else if (prevRegime == 2)
            {
                newRegime = score >= RedScoreOff ? 2 : (score >= AmberScoreOn ? 1 : 0);
            }
            else
            {
                if (score >= RedScoreOn)
                    newRegime = 2;
                else if (score >= AmberScoreOn)
                    newRegime = 1;
                else
                    newRegime = 0;
            }
            regimeState[b] = newRegime;

            // Paint subtle background tint on closed bar
            if (newRegime == 2 && ShowRedBackgroundWash)
                BackBrushes[b] = redWashBrush;
            else if (newRegime == 1 && ShowAmberBackgroundWash)
                BackBrushes[b] = amberWashBrush;

            // ================================================================
            // MODULE 2: 2-STAGE CLEAN V-SHAPE REVERSAL (ARMED -> TRIGGER)
            // ================================================================
            double vSignal = 0.0;
            if (EnableVTurnSignals)
            {
                bool isUp = Close[b] >= Open[b];
                bool isDown = !isUp;
                bool prevIsUp = Close[b + 1] >= Open[b + 1];
                bool isReversalBar = (isUp != prevIsUp);

                // Expire stale arming window or cancel if market enters RED congestion
                if (armedDir != 0 && (absBarIdx - armedBarIdx > ArmWindowBars || newRegime == 2))
                {
                    armedDir = 0;
                }

                // --- Stage 2 Check: Did an Armed V-Reversal just TRIGGER on this Reversal Bar? ---
                if (armedDir != 0 && isReversalBar && newRegime != 2)
                {
                    bool dirMatches = (armedDir == 1 && isUp) || (armedDir == -1 && isDown);
                    bool deltaConfirms = (armedDir == 1 && barDelta[b] > 0) || (armedDir == -1 && barDelta[b] < 0);
                    bool velocityOk = barDurationSec[b] <= Math.Max(15.0, medDur * MaxTurnDurationMult);

                    if (dirMatches && deltaConfirms && velocityOk)
                    {
                        vSignal = armedDir == 1 ? 2.0 : -2.0;
                        lastVTurnDir = armedDir;
                        lastVTurnBarIdx = absBarIdx;
                        lastVTurnPrice = Close[b];

                        string tag = "VTurn_" + absBarIdx;
                        if (armedDir == 1)
                        {
                            Draw.ArrowUp(this, tag, true, b, Low[b] - brickPts * 0.35, VLongArrowColor);
                            if (ShowBarSignalLabels)
                                Draw.Text(this, tag + "_lbl", "V-LONG", b, Low[b] - brickPts * 0.85, VLongArrowColor);
                            if (EnableSoundAlerts && State == State.Realtime)
                                Alert(tag, Priority.High, "Clean V-Bottom Reversal Triggered (LONG)", AlertSoundFile, 5, Brushes.Black, VLongArrowColor);
                        }
                        else
                        {
                            Draw.ArrowDown(this, tag, true, b, High[b] + brickPts * 0.35, VShortArrowColor);
                            if (ShowBarSignalLabels)
                                Draw.Text(this, tag + "_lbl", "V-SHORT", b, High[b] + brickPts * 0.85, VShortArrowColor);
                            if (EnableSoundAlerts && State == State.Realtime)
                                Alert(tag, Priority.High, "Clean V-Top Reversal Triggered (SHORT)", AlertSoundFile, 5, Brushes.Black, VShortArrowColor);
                        }
                        armedDir = 0; // Consumed
                    }
                }

                // --- Stage 1 Check: Arm a V-Reversal Precursor during an Extended Trend Run ---
                if (vSignal == 0.0 && newRegime != 2)
                {
                    double distEma21 = Close[b] - e21;
                    bool ribbonFanned = ribSpread >= compressLimit * 0.85;
                    bool volClimax = Volume[b] >= volSma[b] * ClimaxVolMultiplier;

                    // Potential V-Bottom Arming (extended down leg)
                    if (isDown && curRunDir == -1 && curRunCount >= MinImpulseBricks
                        && (-distEma21) >= StretchFromEma21Bricks * brickPts && ribbonFanned)
                    {
                        int clues = 0;
                        if (volClimax) clues++;

                        // Delta absorption: bar closed red, yet delta turned positive OR shrank sharply vs prior red bar
                        bool deltaAbsorb = barDelta[b] > 0
                            || (barDelta[b + 1] < 0 && barDelta[b] > barDelta[b + 1] * 0.45);
                        if (deltaAbsorb) clues++;

                        // Zero-Lag MACD bullish hook or higher-low divergence
                        bool macdHook = zlemaHist[b] > zlemaHist[b + 1] && zlemaMacd[b] < 0;
                        bool macdDiv = Low[b] <= Low[b + 4] && zlemaMacd[b] > zlemaMacd[b + 4];
                        if (macdHook || macdDiv) clues++;

                        if (clues >= MinPrecursorsRequired)
                        {
                            armedDir = 1;
                            armedBarIdx = absBarIdx;
                            vSignal = 1.0;
                            if (ShowArmedDiamonds)
                                Draw.Diamond(this, "VArmL_" + absBarIdx, true, b, Low[b] - brickPts * 0.35, ArmedDotColor);
                        }
                    }
                    // Potential V-Top Arming (extended up leg)
                    else if (isUp && curRunDir == 1 && curRunCount >= MinImpulseBricks
                        && distEma21 >= StretchFromEma21Bricks * brickPts && ribbonFanned)
                    {
                        int clues = 0;
                        if (volClimax) clues++;

                        // Delta absorption: bar closed green, yet delta turned negative OR shrank sharply vs prior green bar
                        bool deltaAbsorb = barDelta[b] < 0
                            || (barDelta[b + 1] > 0 && barDelta[b] < barDelta[b + 1] * 0.45);
                        if (deltaAbsorb) clues++;

                        // Zero-Lag MACD bearish hook or lower-high divergence
                        bool macdHook = zlemaHist[b] < zlemaHist[b + 1] && zlemaMacd[b] > 0;
                        bool macdDiv = High[b] >= High[b + 4] && zlemaMacd[b] < zlemaMacd[b + 4];
                        if (macdHook || macdDiv) clues++;

                        if (clues >= MinPrecursorsRequired)
                        {
                            armedDir = -1;
                            armedBarIdx = absBarIdx;
                            vSignal = -1.0;
                            if (ShowArmedDiamonds)
                                Draw.Diamond(this, "VArmS_" + absBarIdx, true, b, High[b] + brickPts * 0.35, ArmedDotColor);
                        }
                    }
                }
            }

            // Publish plots
            Values[0][b] = newRegime;
            Values[1][b] = score;
            Values[2][b] = vSignal;

            // Update Traffic Light HUD Badge
            if (ShowHudBadge)
                UpdateHudBadge(newRegime, score, er, flips, ribSpread, glueCount, glueLabel, absBarIdx);
        }

        private void UpdateHudBadge(int regime, double score, double er, int flips, double ribSpread, int glueCount, string glueLabel, int absBarIdx)
        {
            string status;
            Brush bg;
            if (regime == 2)
            {
                status = string.Format("RED LIGHT - CONGESTION ({0:F0}) | NO ENTRY", score);
                bg = Brushes.DarkRed;
            }
            else if (regime == 1)
            {
                status = string.Format("AMBER - TIGHT / CAUTION ({0:F0})", score);
                bg = Brushes.DarkGoldenrod;
            }
            else
            {
                status = string.Format("GREEN - CLEAN FLOW ({0:F0})", score);
                bg = Brushes.DarkGreen;
            }

            string gluePart = glueCount >= 2 ? string.Format("   Glue: {0}/3 ({1})", glueCount, glueLabel) : "";
            string detail = string.Format("\nER: {0:P0}   Flips: {1}   EMA Fan: {2:F1} pts{3}", er, flips, ribSpread, gluePart);

            // Show active V-Turn signal or Armed precursor directly below the status line inside the HUD box
            string sigLine = "";
            if (EnableVTurnSignals)
            {
                int barsSinceTurn = absBarIdx - lastVTurnBarIdx;
                if (lastVTurnDir != 0 && barsSinceTurn >= 0 && barsSinceTurn <= 6 && regime != 2)
                {
                    string dirTxt = lastVTurnDir == 1 ? "V-LONG" : "V-SHORT";
                    string ageTxt = barsSinceTurn == 0 ? "NOW" : (barsSinceTurn == 1 ? "1 bar ago" : barsSinceTurn + " bars ago");
                    sigLine = string.Format("\nSIGNAL: {0} @ {1:F2} ({2})", dirTxt, lastVTurnPrice, ageTxt);
                }
                else if (ShowArmedDiamonds && armedDir == 1)
                {
                    sigLine = "\nPRECURSOR: V-BOTTOM ARMED (Watch Green Reversal)";
                }
                else if (ShowArmedDiamonds && armedDir == -1)
                {
                    sigLine = "\nPRECURSOR: V-TOP ARMED (Watch Red Reversal)";
                }
            }

            TextPosition pos = TextPosition.TopRight;
            switch (HudPosition)
            {
                case TrafficLightHudCorner.UpperLeft:
                    pos = TextPosition.TopLeft;
                    break;
                case TrafficLightHudCorner.LowerLeft:
                    pos = TextPosition.BottomLeft;
                    break;
                case TrafficLightHudCorner.LowerRight:
                    pos = TextPosition.BottomRight;
                    break;
                default:
                    pos = TextPosition.TopRight;
                    break;
            }

            Draw.TextFixed(
                this,
                "UniRenkoTrafficLightHUD",
                " " + status + detail + sigLine + " ",
                pos,
                hudTextBrush,
                new SimpleFont("Consolas", 11) { Bold = true },
                Brushes.WhiteSmoke,
                bg,
                88
            );
        }

        #region Properties

        [NinjaScriptProperty]
        [Range(6, 40)]
        [Display(Name = "Lookback Bars", Description = "Bars used for Efficiency Ratio, direction flips, and EMA21 cross count.", Order = 1, GroupName = "1. Congestion Red Light")]
        public int LookbackBars { get; set; }

        [NinjaScriptProperty]
        [Range(0.10, 0.60)]
        [Display(Name = "Efficiency Red Threshold", Description = "Below this net-to-gross ratio scores full chop points.", Order = 2, GroupName = "1. Congestion Red Light")]
        public double EfficiencyRedThreshold { get; set; }

        [NinjaScriptProperty]
        [Range(2, 10)]
        [Display(Name = "Min Flips For Chop", Description = "Direction reversals inside lookback window that signal chop.", Order = 3, GroupName = "1. Congestion Red Light")]
        public int MinFlipsForChop { get; set; }

        [NinjaScriptProperty]
        [Range(2.0, 15.0)]
        [Display(Name = "EMA Ribbon Compress (Bricks)", Description = "EMA(13..89) spread <= N trend bricks is treated as braided/flat (auto-scales 20U/40U/80U).", Order = 4, GroupName = "1. Congestion Red Light")]
        public double RibbonCompressBricks { get; set; }

        [NinjaScriptProperty]
        [Range(2, 8)]
        [Display(Name = "EMA21 Crosses For Chop", Description = "Price whipsaws across EMA(21) within lookback.", Order = 5, GroupName = "1. Congestion Red Light")]
        public int Ema21CrossesForChop { get; set; }

        [NinjaScriptProperty]
        [Range(0.35, 0.95)]
        [Display(Name = "Swing Overlap Threshold", Description = "Vertical overlap ratio between last 2 swings signaling sticky glue.", Order = 6, GroupName = "1. Congestion Red Light")]
        public double SwingOverlapThreshold { get; set; }

        [NinjaScriptProperty]
        [Range(1.2, 5.0)]
        [Display(Name = "Slow Bar Multiplier", Description = "3-bar avg duration >= X times rolling 30-bar median signals stalling.", Order = 7, GroupName = "1. Congestion Red Light")]
        public double SlowBarMultiplier { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Enable VWAP+POC+200 Glue Filter", Description = "Adds early congestion weight when Session VWAP, Session POC, and EMA 200 congregate around price.", Order = 8, GroupName = "1. Congestion Red Light")]
        public bool EnableGlueFilter { get; set; }

        [NinjaScriptProperty]
        [Range(2.0, 12.0)]
        [Display(Name = "Magnet Cluster Radius (Bricks)", Description = "Distance in trend bricks within which VWAP, POC, and EMA200 count as stacked glue (5 = 25 pts on 20U, 50 pts on 40U).", Order = 9, GroupName = "1. Congestion Red Light")]
        public double MagnetClusterBricks { get; set; }

        [NinjaScriptProperty]
        [Range(45, 95)]
        [Display(Name = "Red Light Score ON", Description = "Score >= this value activates RED LIGHT.", Order = 10, GroupName = "1. Congestion Red Light")]
        public int RedScoreOn { get; set; }

        [NinjaScriptProperty]
        [Range(30, 85)]
        [Display(Name = "Red Light Score OFF (Hysteresis)", Description = "Score must fall below this (or break out) to clear RED LIGHT.", Order = 11, GroupName = "1. Congestion Red Light")]
        public int RedScoreOff { get; set; }

        [NinjaScriptProperty]
        [Range(20, 75)]
        [Display(Name = "Amber Score ON", Description = "Score >= this value activates AMBER caution.", Order = 12, GroupName = "1. Congestion Red Light")]
        public int AmberScoreOn { get; set; }

        [NinjaScriptProperty]
        [Range(2, 10)]
        [Display(Name = "Breakout Bricks To Clear Red", Description = "Consecutive same-color bricks that immediately override RED LIGHT.", Order = 13, GroupName = "1. Congestion Red Light")]
        public int BreakoutBricksToClearRed { get; set; }

        // --- V-Shape Precursor Group ---

        [NinjaScriptProperty]
        [Display(Name = "Enable V-Turn Precursor", Description = "Enable 2-stage Armed -> Clean V-Reversal signals.", Order = 1, GroupName = "2. Clean V-Shape Precursor")]
        public bool EnableVTurnSignals { get; set; }

        [NinjaScriptProperty]
        [Range(3, 15)]
        [Display(Name = "Min Impulse Bricks", Description = "Minimum consecutive trend bricks before arming a V-reversal.", Order = 2, GroupName = "2. Clean V-Shape Precursor")]
        public int MinImpulseBricks { get; set; }

        [NinjaScriptProperty]
        [Range(1.5, 12.0)]
        [Display(Name = "Stretch From EMA21 (Bricks)", Description = "Minimum displacement from EMA(21) in trend bricks.", Order = 3, GroupName = "2. Clean V-Shape Precursor")]
        public double StretchFromEma21Bricks { get; set; }

        [NinjaScriptProperty]
        [Range(1.1, 4.0)]
        [Display(Name = "Climax Volume Multiplier", Description = "Volume >= X times VOLMA to count as climax.", Order = 4, GroupName = "2. Clean V-Shape Precursor")]
        public double ClimaxVolMultiplier { get; set; }

        [NinjaScriptProperty]
        [Range(3, 30)]
        [Display(Name = "Volume Average Period", Description = "SMA period for volume climax comparison (matches VOLMA 9).", Order = 5, GroupName = "2. Clean V-Shape Precursor")]
        public int VolAvgPeriod { get; set; }

        [NinjaScriptProperty]
        [Range(1, 6)]
        [Display(Name = "Arm Window (Bars)", Description = "Bars after V-ARMED dot in which Reversal Bar #1 can trigger V-TURN.", Order = 6, GroupName = "2. Clean V-Shape Precursor")]
        public int ArmWindowBars { get; set; }

        [NinjaScriptProperty]
        [Range(1.0, 5.0)]
        [Display(Name = "Max Turn Bar Speed Mult", Description = "Reversal brick duration must be <= X times median duration.", Order = 7, GroupName = "2. Clean V-Shape Precursor")]
        public double MaxTurnDurationMult { get; set; }

        [NinjaScriptProperty]
        [Range(1, 3)]
        [Display(Name = "Min Precursors Required (1-3)", Description = "How many of Volume Climax / Delta Absorption / MACD Divergence must align.", Order = 8, GroupName = "2. Clean V-Shape Precursor")]
        public int MinPrecursorsRequired { get; set; }

        // --- Visuals & Alerts Group ---

        [NinjaScriptProperty]
        [Display(Name = "Show HUD Badge", Order = 1, GroupName = "3. Visuals & Alerts")]
        public bool ShowHudBadge { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "HUD Corner Position", Description = "Choose UpperRight, UpperLeft, LowerLeft, or LowerRight.", Order = 2, GroupName = "3. Visuals & Alerts")]
        public TrafficLightHudCorner HudPosition { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Show V-Armed Diamonds", Description = "Off by default (Stage 2 V-LONG/V-SHORT arrows still fire normally without cluttering bars with yellow diamonds).", Order = 3, GroupName = "3. Visuals & Alerts")]
        public bool ShowArmedDiamonds { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Show V-LONG/V-SHORT Text On Candles", Description = "Off by default (signal shows directly inside the HUD status box; only clean arrows plot on candles).", Order = 4, GroupName = "3. Visuals & Alerts")]
        public bool ShowBarSignalLabels { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Show Red Congestion Tint", Order = 5, GroupName = "3. Visuals & Alerts")]
        public bool ShowRedBackgroundWash { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Show Amber Caution Tint", Order = 6, GroupName = "3. Visuals & Alerts")]
        public bool ShowAmberBackgroundWash { get; set; }

        [NinjaScriptProperty]
        [Range(5, 45)]
        [Display(Name = "Background Tint Opacity (%)", Order = 7, GroupName = "3. Visuals & Alerts")]
        public int WashOpacity { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Enable Audio Alerts", Order = 8, GroupName = "3. Visuals & Alerts")]
        public bool EnableSoundAlerts { get; set; }

        [NinjaScriptProperty]
        [Display(Name = "Alert Sound File", Order = 9, GroupName = "3. Visuals & Alerts")]
        public string AlertSoundFile { get; set; }

        [XmlIgnore]
        [Display(Name = "Red Light Color", Order = 10, GroupName = "3. Visuals & Alerts")]
        public Brush RedLightColor { get; set; }
        [Browsable(false)]
        public string RedLightColorSerializable
        {
            get { return Serialize.BrushToString(RedLightColor); }
            set { RedLightColor = Serialize.StringToBrush(value); }
        }

        [XmlIgnore]
        [Display(Name = "Amber Light Color", Order = 11, GroupName = "3. Visuals & Alerts")]
        public Brush AmberLightColor { get; set; }
        [Browsable(false)]
        public string AmberLightColorSerializable
        {
            get { return Serialize.BrushToString(AmberLightColor); }
            set { AmberLightColor = Serialize.StringToBrush(value); }
        }

        [XmlIgnore]
        [Display(Name = "Green Light Color", Order = 12, GroupName = "3. Visuals & Alerts")]
        public Brush GreenLightColor { get; set; }
        [Browsable(false)]
        public string GreenLightColorSerializable
        {
            get { return Serialize.BrushToString(GreenLightColor); }
            set { GreenLightColor = Serialize.StringToBrush(value); }
        }

        [XmlIgnore]
        [Display(Name = "V-Armed Diamond Color", Order = 13, GroupName = "3. Visuals & Alerts")]
        public Brush ArmedDotColor { get; set; }
        [Browsable(false)]
        public string ArmedDotColorSerializable
        {
            get { return Serialize.BrushToString(ArmedDotColor); }
            set { ArmedDotColor = Serialize.StringToBrush(value); }
        }

        [XmlIgnore]
        [Display(Name = "V-Long Arrow Color", Order = 14, GroupName = "3. Visuals & Alerts")]
        public Brush VLongArrowColor { get; set; }
        [Browsable(false)]
        public string VLongArrowColorSerializable
        {
            get { return Serialize.BrushToString(VLongArrowColor); }
            set { VLongArrowColor = Serialize.StringToBrush(value); }
        }

        [XmlIgnore]
        [Display(Name = "V-Short Arrow Color", Order = 15, GroupName = "3. Visuals & Alerts")]
        public Brush VShortArrowColor { get; set; }
        [Browsable(false)]
        public string VShortArrowColorSerializable
        {
            get { return Serialize.BrushToString(VShortArrowColor); }
            set { VShortArrowColor = Serialize.StringToBrush(value); }
        }

        [Browsable(false)]
        [XmlIgnore]
        public Series<double> Regime => Values[0];

        [Browsable(false)]
        [XmlIgnore]
        public Series<double> ChopScore => Values[1];

        [Browsable(false)]
        [XmlIgnore]
        public Series<double> VSignal => Values[2];

        #endregion
    }
}
