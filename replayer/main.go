package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"math"
	"net/http"
	"os"
	"sort"
	"sync"
	"sync/atomic"
	"time"
)

type Request struct { Method string `json:"method"`; Path string `json:"path"`; Body json.RawMessage `json:"body"` }
type Workload struct { Requests []Request `json:"requests"` }
type Diff struct { Path string `json:"path"`; Kind string `json:"kind"`; Baseline any `json:"baseline,omitempty"`; Canary any `json:"canary,omitempty"` }
type Report struct { BaselineP50 float64 `json:"baseline_p50_ms"`; BaselineP95 float64 `json:"baseline_p95_ms"`; BaselineP99 float64 `json:"baseline_p99_ms"`; CanaryP50 float64 `json:"canary_p50_ms"`; CanaryP95 float64 `json:"canary_p95_ms"`; CanaryP99 float64 `json:"canary_p99_ms"`; Total int `json:"total"`; StatusMismatches int `json:"status_mismatches"`; Diffs []Diff `json:"diffs"` }
type result struct { baselineStatus, canaryStatus int; baselineLatency, canaryLatency float64; diffs []Diff }
type metrics struct { completed atomic.Uint64; errors atomic.Uint64; active atomic.Int64 }

func (m *metrics) handler(w http.ResponseWriter, _ *http.Request) { w.Header().Set("Content-Type", "text/plain; version=0.0.4"); fmt.Fprintf(w, "canarygate_replayer_requests_total %d\ncanarygate_replayer_errors_total %d\ncanarygate_replayer_active_workers %d\n", m.completed.Load(), m.errors.Load(), m.active.Load()) }
func call(client *http.Client, target string, input Request) (int, []byte, float64, error) { req,err:=http.NewRequest(input.Method,target+input.Path,bytes.NewReader(input.Body));if err!=nil{return 0,nil,0,err};req.Header.Set("Content-Type","application/json");started:=time.Now();resp,err:=client.Do(req);elapsed:=float64(time.Since(started).Microseconds())/1000;if err!=nil{return 0,nil,elapsed,err};defer resp.Body.Close();body,err:=io.ReadAll(io.LimitReader(resp.Body,1<<20));return resp.StatusCode,body,elapsed,err }
func compareJSON(baseline, canary any, path string, diffs *[]Diff) { baseObject,baseOK:=baseline.(map[string]any);canaryObject,canaryOK:=canary.(map[string]any);if baseOK&&canaryOK {for key,baseValue:=range baseObject {canaryValue,found:=canaryObject[key];if !found{*diffs=append(*diffs,Diff{Path:path+"."+key,Kind:"removed_field",Baseline:baseValue});continue};compareJSON(baseValue,canaryValue,path+"."+key,diffs)};for key,canaryValue:=range canaryObject{if _,found:=baseObject[key];!found{*diffs=append(*diffs,Diff{Path:path+"."+key,Kind:"added_field",Canary:canaryValue})}};return};if fmt.Sprintf("%T",baseline)!=fmt.Sprintf("%T",canary){*diffs=append(*diffs,Diff{Path:path,Kind:"type_changed",Baseline:fmt.Sprintf("%T",baseline),Canary:fmt.Sprintf("%T",canary)});return};if fmt.Sprintf("%v",baseline)!=fmt.Sprintf("%v",canary){*diffs=append(*diffs,Diff{Path:path,Kind:"value_changed",Baseline:baseline,Canary:canary})} }
func percentile(values []float64, p float64) float64 { if len(values)==0{return 0};copyValues:=append([]float64(nil),values...);sort.Float64s(copyValues);index:=int(math.Ceil(p*float64(len(copyValues))))-1;if index<0{index=0};return copyValues[index] }
func replay(work Workload, baseline, canary string, concurrency int, collector *metrics) Report { jobs:=make(chan Request);results:=make(chan result);client:=&http.Client{Timeout:10*time.Second};var workers sync.WaitGroup;for worker:=0;worker<concurrency;worker++{workers.Add(1);go func(){defer workers.Done();collector.active.Add(1);defer collector.active.Add(-1);for request:=range jobs{baseStatus,baseBody,baseLatency,baseErr:=call(client,baseline,request);canaryStatus,canaryBody,canaryLatency,canaryErr:=call(client,canary,request);if baseErr!=nil||canaryErr!=nil{collector.errors.Add(1)};var baseJSON,canaryJSON any;_ = json.Unmarshal(baseBody,&baseJSON);_ = json.Unmarshal(canaryBody,&canaryJSON);diffs:=[]Diff{};if baseStatus!=canaryStatus{diffs=append(diffs,Diff{Path:"$status",Kind:"status_changed",Baseline:baseStatus,Canary:canaryStatus})};compareJSON(baseJSON,canaryJSON,"$",&diffs);collector.completed.Add(1);results<-result{baseStatus,canaryStatus,baseLatency,canaryLatency,diffs}}}()};go func(){for _,request:=range work.Requests{jobs<-request};close(jobs);workers.Wait();close(results)}();report:=Report{};baseLatencies,canaryLatencies:=[]float64{},[]float64{};for item:=range results{report.Total++;baseLatencies=append(baseLatencies,item.baselineLatency);canaryLatencies=append(canaryLatencies,item.canaryLatency);if item.baselineStatus!=item.canaryStatus{report.StatusMismatches++};report.Diffs=append(report.Diffs,item.diffs...)};report.BaselineP50=percentile(baseLatencies,.50);report.BaselineP95=percentile(baseLatencies,.95);report.BaselineP99=percentile(baseLatencies,.99);report.CanaryP50=percentile(canaryLatencies,.50);report.CanaryP95=percentile(canaryLatencies,.95);report.CanaryP99=percentile(canaryLatencies,.99);return report }
func main(){baseline:=flag.String("baseline","","baseline URL");canary:=flag.String("canary","","canary URL");workloadPath:=flag.String("workload","workload.json","JSON workload");concurrency:=flag.Int("concurrency",10,"bounded worker count");requests:=flag.Int("requests",0,"repeat workload to this many requests");metricsAddress:=flag.String("metrics-address","","optional Prometheus bind address, e.g. :9090");flag.Parse();if *baseline==""||*canary==""||*concurrency<1{fmt.Fprintln(os.Stderr,"-baseline, -canary, and a positive -concurrency are required");os.Exit(2)};raw,err:=os.ReadFile(*workloadPath);if err!=nil{panic(err)};var work Workload;if err=json.Unmarshal(raw,&work);err!=nil{panic(err)};if *requests>0&&len(work.Requests)>0{expanded:=make([]Request,0,*requests);for i:=0;i<*requests;i++{expanded=append(expanded,work.Requests[i%len(work.Requests)])};work.Requests=expanded};collector:=&metrics{};if *metricsAddress!=""{mux:=http.NewServeMux();mux.HandleFunc("/metrics",collector.handler);go http.ListenAndServe(*metricsAddress,mux)};_ = json.NewEncoder(os.Stdout).Encode(replay(work,*baseline,*canary,*concurrency,collector))}
