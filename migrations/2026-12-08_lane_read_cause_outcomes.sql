-- 12-08(Seth,T-482 / T-483 派活前):lane 要量「因」与 CIS 分项对等权面板的挑选力,读不到这四张。
-- 都是研究数据(因的快照、正式序列的 30 天结果、系统的 regime 标签、conviction 引擎的判语),派生版本早已在公开接口上;
-- 私有的(regime_calls = Jazz 签的判断、live_account_daily 等)不在其中。只开 SELECT;写入仍只有服务端。同时进 /lane 名单。
grant select on public.cause_snapshots_daily to anon;
drop policy if exists lane_read on public.cause_snapshots_daily;
create policy lane_read on public.cause_snapshots_daily for select to anon using (true);

grant select on public.cis_standard_outcomes to anon;
drop policy if exists lane_read on public.cis_standard_outcomes;
create policy lane_read on public.cis_standard_outcomes for select to anon using (true);

grant select on public.regime_daily to anon;
drop policy if exists lane_read on public.regime_daily;
create policy lane_read on public.regime_daily for select to anon using (true);

grant select on public.conviction_verdicts_daily to anon;
drop policy if exists lane_read on public.conviction_verdicts_daily;
create policy lane_read on public.conviction_verdicts_daily for select to anon using (true);
