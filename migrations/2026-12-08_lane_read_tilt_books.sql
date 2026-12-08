-- 12-08(Seth,答 §B-auto-1208-0422 ①):两本 ② 纸面账 lane 读不到 —— T-477(另外三本 ② 的随机本底)永远做不了逐日核对。
-- 同形的 cis_tilt_daily / treatment_tilt_daily 早就是 lane 可读(2026-11-04_treatment_tilt_daily.sql 同一写法);
-- 这两张建表时按默认收回了 anon,没有跟上。只读、只开 SELECT;写入仍只有服务端。同时进 src/api/lane_read_allowlist.json。
grant select on public.tokenization_tilt_daily to anon;
drop policy if exists lane_read on public.tokenization_tilt_daily;
create policy lane_read on public.tokenization_tilt_daily for select to anon using (true);

grant select on public.beta_plus_daily to anon;
drop policy if exists lane_read on public.beta_plus_daily;
create policy lane_read on public.beta_plus_daily for select to anon using (true);
