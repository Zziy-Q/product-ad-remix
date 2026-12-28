"""第三步选项、离线制稿、实际送审附件以及退回路径。"""
import copy
import json
import subprocess
import unittest
from pathlib import Path

import production as p
import review_proof as proof
import test_scope


class LocalReplica(unittest.TestCase):
    def setUp(self):
        self.t = t = test_scope.ScopeTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.images()
        src = t.root / 'speech.mp4'
        subprocess.run(['ffmpeg', '-v','error','-f','lavfi','-i','color=blue:s=64x64:r=5:d=4',
                        '-f','lavfi','-i','anullsrc=r=44100:cl=mono:d=4.15','-c:v','libx264','-c:a','aac',
                        str(src)], check=True)
        p.import_file(*t.args,'source','ad',src,'A')
        self.choice = t.choice(workflow='local-replica')
        self.selection = dict(choice=self.choice, analysis_video='source')
        self.options = dict(model='K-Seedance-2.6-flash',seconds=5,resolution='480p',ratio='9:16')
        shot = dict.fromkeys('画面 运镜 动作 保留 替换 画面文字 字幕 口播 中文 环境音'.split(), '无')
        shot.update(end_frame=10,素材='side,front',替换='商品',逐镜提示词='侧面提起盖子。',开始='合',
                    结束='开',连续=False,needs=[['侧面','合'],['正面','开']])
        self.raw = dict(prompt='展示新品，保留音频1。',images=['front','side'],
                        labels={'side':['侧面','合'],'front':['正面','开']},
                        shots=[shot,dict(shot,end_frame=20,开始='开',连续=True,素材='front',
                                          needs=[['正面','开']],逐镜提示词='放手后保持打开。')])
        self.out = t.root/'out'

    def select(self,**changes):
        self.t.spec.write_text(json.dumps(dict(self.selection,**changes)))
        return p.select_video(*self.t.args,'A','one',self.t.spec)

    def make(self):
        import local_replica
        t = self.t
        original,options = t.root/'raw.json',t.root/'params.json'
        original.write_text(json.dumps(self.raw,ensure_ascii=False))
        options.write_text(json.dumps(self.options))
        local_replica.run(*t.args,'A','one','local-task',original,options,self.out)
        return p.read_json(self.out/'request.json')

    def test_selection_keeps_original_name_and_old_versions(self):
        skills = json.loads(subprocess.check_output(['python3','-B',str(Path(p.__file__).with_name('production.py')),'skills']))
        self.assertEqual(set(skills),{'chatcut-ugc','workbench','local-replica',proof.COPY,proof.BOARD})
        self.assertEqual(skills['local-replica']['label'],'本地-爆款复刻')
        self.assertEqual(skills['chatcut-ugc']['original_name'],'UGC Product Ad Recreation')
        self.assertEqual(skills['chatcut-ugc']['package_name'],'ugc-ad-video-recreation')
        t = self.t
        selected = t.prepare('A','two','chatcut-ugc')
        snapshot = p.read_json(selected)
        self.assertEqual(snapshot['video_skill']['original_name'],'UGC Product Ad Recreation')
        current_heading = proof.heading(snapshot)
        for key in ('original_name','package_name'):
            del snapshot['video_skill'][key]
        proof.check_catalog(snapshot)
        self.assertEqual(current_heading, proof.heading(snapshot), '旧画布依赖固定的送审标题复原原稿')
        snapshot['video_skill']['version']='different'
        with self.assertRaises(ValueError):
            proof.check_catalog(snapshot)

    def test_same_input_reusable_only_for_same_attempt(self):
        self.select()
        out = self.make()
        self.assertEqual(self.make(),out)
        self.assertEqual(out['videos'],[])
        self.assertEqual(out['replacement']['sources']['videos'],[])
        self.assertFalse(list(self.out.glob('*.mp4')))
        self.assertEqual(out['images'],['asset-front.png','asset-side.png'])
        self.assertEqual(len(out['audios']),1)
        self.assertIn('图1为正面、开',out['prompt'])
        self.assertIn('参考图2、图1',out['storyboard'][0])
        self.assertIn('2.00–4.00秒',out['storyboard'][1])
        self.assertIn('本地-爆款复刻',out['notes'])
        rep = out['replacement']
        manifest = proof.decode(rep)
        parts = [out['prompt'], *out['storyboard']]
        proof.validate(manifest,rep,out['notes'],parts,'reference')
        for change in ('source','views','audio','mode','videos','draft'):
            m,r=copy.deepcopy(manifest),copy.deepcopy(rep)
            if change=='source': m['draft']['analysis_video']='srcB'
            if change=='views': m['views'][0]['description']='错误'
            if change=='audio': r['sources']['audios'][0]['sha256']='wrong'
            if change=='videos': r['sources']['videos']=[{}]
            if change=='draft': m['draft']['shots'][0]['连续']=True
            with self.subTest(change=change),self.assertRaises(ValueError):
                proof.validate(m,r,out['notes'],parts,'edit' if change=='mode' else 'reference')
        self.raw['prompt']='不同的方案'
        with self.assertRaises(ValueError):
            self.make()

    def test_must_explicitly_choose_local_and_have_original_audio(self):
        with self.assertRaises((ValueError,FileNotFoundError)):self.make()
        for change in [dict(choice=dict(self.choice,confirmed=False)),dict(analysis_video='srcB'),
                       dict(videos=['source']),dict(choice=self.t.choice())]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.select(**change)
        self.select(analysis_video='srcA')
        with self.assertRaises(ValueError):self.make()
        self.assertFalse(self.out.exists())

    def test_reject_conflicting_shots_and_leaking_reference_video(self):
        self.select()
        good = copy.deepcopy(self.raw)
        for change in [dict(开始='合'),dict(needs=[['正面','合']]),dict(素材='missing'),
                       dict(逐镜提示词='照着视频1做。'),dict(连续='是'),dict(end_frame=19)]:
            self.raw = copy.deepcopy(good)
            self.raw['shots'][1].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.make()
        self.raw = good
        self.options['videos']=['source']
        with self.assertRaises(ValueError):self.make()
        self.assertFalse(self.out.exists())
        del self.options['videos']
        self.make()

    def test_cuts_and_state_must_be_accounted_for(self):
        with self.assertRaises(ValueError):
            proof.local_board(self.raw,[7,10])
        self.raw["ignored_cuts"] = {"7":"核实为同一机位手部遮挡"}
        self.assertEqual(len(proof.local_board(self.raw,[7,10])),2)
        self.raw["shots"][0]["needs"] = [["正面","合"],["正面","开"]]
        with self.assertRaisesRegex(ValueError,"同一张"):
            proof.local_board(self.raw,[7,10])

    def test_retest_extracts_only_within_batch(self):
        import workflow
        import local_replica
        import isolated
        import sys
        t = self.t
        args = (t.root, "retest")
        p.create_batch(*args, "retest")
        for name, role in [("product","product"),("site","landing")]:
            p.import_file(*args,name,role,t.image)
        p.import_file(*args,"source","ad",t.root/"speech.mp4","A")
        with self.assertRaises(ValueError):
            p.import_file(*args,"foreign","audio",t.image,"A")
        workflow.plan(*args,t.config)
        for item, file in [("front", t.image),("side",t.root/"B.png"),("page",t.image)]:
            workflow.receive(*args,item,file)
        folder=t.root/"batches/retest"
        p.write_once(folder/"selected.json",dict(self.selection,choice=dict(self.choice,batch_id="retest")))
        p.select_video(*args,"A","one",folder/"selected.json")
        p.write_once(folder/"raw.json",self.raw)
        p.write_once(folder/"params.json",self.options)
        action=["A","one","shot",str(folder/"raw.json"),str(folder/"params.json"),str(folder/"out")]
        if sys.platform=="darwin" and Path("/usr/bin/sandbox-exec").exists():
            try:
                isolated.run(*args,"local_replica",action)
            except subprocess.CalledProcessError as e:
                self.fail(e.stderr)
        else:
            local_replica.run(*args,*action)
        self.assertEqual(p.read_json(folder/"out/request.json")['videos'],[])
        self.assertFalse(p.verify(*args)['missing_roles'])

    def test_audio_padding_may_be_corrected_before_plan_is_saved(self):
        self.select()
        self.options["seconds"] = 4
        with self.assertRaisesRegex(ValueError, "MP3"):
            self.make()
        self.assertFalse(self.out.exists())
        self.options["seconds"] = 5
        self.assertEqual(self.make()["seconds"], 5)
