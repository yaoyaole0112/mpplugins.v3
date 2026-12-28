import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, c as cloneTask, n as normalizeTask, f as formatBytes, u as unwrapResponse, t as taskStateMeta, a as formatDateTime, b as formatDuration, d as torrentProgress, e as normalizeSettings } from './_plugin-vue_export-helper-DGByyuTL.js';

const {unref:_unref$2,toDisplayString:_toDisplayString$3,createTextVNode:_createTextVNode$2,resolveComponent:_resolveComponent$3,withCtx:_withCtx$2,createVNode:_createVNode$3,createElementVNode:_createElementVNode$3,openBlock:_openBlock$3,createBlock:_createBlock$2,createCommentVNode:_createCommentVNode$3,createElementBlock:_createElementBlock$3,withModifiers:_withModifiers} = await importShared('vue');


const _hoisted_1$3 = { class: "editor-section" };
const _hoisted_2$3 = { class: "editor-section__head" };
const _hoisted_3$3 = { class: "editor-switches" };
const _hoisted_4$2 = { class: "editor-section" };
const _hoisted_5$2 = { class: "editor-section" };
const _hoisted_6$2 = { class: "editor-section" };
const _hoisted_7$2 = { class: "editor-switches" };
const _hoisted_8$2 = {
  key: 0,
  class: "text-caption text-medium-emphasis"
};
const _hoisted_9$2 = { class: "editor-recent-rule" };
const _hoisted_10$2 = {
  key: 1,
  class: "text-body-2 text-medium-emphasis mb-2"
};
const _hoisted_11$2 = { class: "editor-section" };
const _hoisted_12$2 = { class: "editor-section" };
const _hoisted_13$2 = { class: "editor-section" };
const _hoisted_14$2 = { class: "editor-section" };
const _hoisted_15$2 = { class: "editor-section__head" };
const _hoisted_16$2 = { class: "text-subtitle-1 font-weight-medium" };
const _hoisted_17$2 = { class: "text-body-2 text-medium-emphasis" };
const _hoisted_18$2 = { class: "editor-section" };
const _hoisted_19$2 = { class: "editor-section" };
const _hoisted_20$2 = { class: "editor-switches" };

const {computed: computed$2,ref: ref$2,watch: watch$2} = await importShared('vue');

const {useDisplay} = await importShared('vuetify');


const _sfc_main$3 = {
  __name: 'TaskEditorDialog',
  props: {
  modelValue: { type: Boolean, default: false },
  task: { type: Object, default: () => ({}) },
  sites: { type: Array, default: () => [] },
  downloaders: { type: Array, default: () => [] },
  downloadCategories: { type: Array, default: () => [] },
  globalDynamicDelete: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
},
  emits: ['update:modelValue', 'save', 'dedup-settings'],
  setup(__props, { emit: __emit }) {

const props = __props;

const emit = __emit;
const display = useDisplay();
const formRef = ref$2(null);
const activeTab = ref$2('base');
const localTask = ref$2(cloneTask());

const dialogTitle = computed$2(() => (localTask.value.id ? '编辑刷流任务' : '新建刷流任务'));
// 避免 Vuetify 输入组件的 tag 属性名冲突导致下载器标签显示或写回丢失。
const downloaderTag = computed$2({
  get: () => localTask.value.tag || '',
  set: value => {
    localTask.value.tag = String(value || '').trim() || null;
  },
});
const siteName = computed$2(() => props.sites.find(item => item.value === Number(localTask.value.site_id))?.title || '未选择');
const scheduleText = computed$2(() => localTask.value.cron || `每 ${localTask.value.brush_interval || 10} 分钟`);
const legacyTypes = {
  movie: '电影', tv: '剧集', short_drama: '短剧', variety: '综艺', anime: '动漫',
  sports: '体育', documentary: '纪录片', mv: 'MV', music: '音乐',
};
const legacyFilter = computed$2(() => localTask.value.download_categories === null && localTask.value.download_types?.length);
const categoryOptions = computed$2(() => {
  const options = [...props.downloadCategories];
  const available = new Set(options.map(item => item.value));
  for (const value of localTask.value.download_categories || []) {
    if (!available.has(value)) options.push({ value, title: `${value.split(':').slice(1).join(':')}（已不可用）` });
  }
  return options
});

// 每次打开弹窗都从服务端任务快照重新创建本地草稿。
watch$2(
  () => props.modelValue,
  visible => {
    if (!visible) return
    localTask.value = cloneTask(props.task);
    activeTab.value = 'base';
  },
);

// 关闭编辑器并丢弃尚未保存的草稿。
function closeDialog() {
  emit('update:modelValue', false);
}

// 校验必填项后提交标准化任务数据。
async function saveTask() {
  const result = await formRef.value?.validate();
  if (result && !result.valid) return
  emit('save', normalizeTask(localTask.value));
}

return (_ctx, _cache) => {
  const _component_VToolbarTitle = _resolveComponent$3("VToolbarTitle");
  const _component_VSpacer = _resolveComponent$3("VSpacer");
  const _component_VBtn = _resolveComponent$3("VBtn");
  const _component_VToolbar = _resolveComponent$3("VToolbar");
  const _component_VDivider = _resolveComponent$3("VDivider");
  const _component_VTab = _resolveComponent$3("VTab");
  const _component_VTabs = _resolveComponent$3("VTabs");
  const _component_VChip = _resolveComponent$3("VChip");
  const _component_VTextField = _resolveComponent$3("VTextField");
  const _component_VCol = _resolveComponent$3("VCol");
  const _component_VSelect = _resolveComponent$3("VSelect");
  const _component_VRow = _resolveComponent$3("VRow");
  const _component_VSwitch = _resolveComponent$3("VSwitch");
  const _component_VWindowItem = _resolveComponent$3("VWindowItem");
  const _component_VBtnToggle = _resolveComponent$3("VBtnToggle");
  const _component_VWindow = _resolveComponent$3("VWindow");
  const _component_VSheet = _resolveComponent$3("VSheet");
  const _component_VForm = _resolveComponent$3("VForm");
  const _component_VCardText = _resolveComponent$3("VCardText");
  const _component_VCard = _resolveComponent$3("VCard");
  const _component_VDialog = _resolveComponent$3("VDialog");

  return (_openBlock$3(), _createBlock$2(_component_VDialog, {
    "model-value": __props.modelValue,
    scrollable: "",
    fullscreen: _unref$2(display).smAndDown.value,
    "max-width": "74rem",
    "onUpdate:modelValue": _cache[53] || (_cache[53] = value => emit('update:modelValue', value))
  }, {
    default: _withCtx$2(() => [
      _createVNode$3(_component_VCard, { class: "resourceflow-editor" }, {
        default: _withCtx$2(() => [
          _createVNode$3(_component_VToolbar, {
            color: "transparent",
            density: "comfortable",
            class: "resourceflow-editor__toolbar"
          }, {
            default: _withCtx$2(() => [
              _createVNode$3(_component_VToolbarTitle, null, {
                default: _withCtx$2(() => [
                  _createTextVNode$2(_toDisplayString$3(dialogTitle.value), 1)
                ]),
                _: 1
              }),
              _createVNode$3(_component_VSpacer),
              _createVNode$3(_component_VBtn, {
                color: "primary",
                variant: "flat",
                "prepend-icon": "mdi-content-save",
                loading: __props.saving,
                onClick: saveTask
              }, {
                default: _withCtx$2(() => [...(_cache[54] || (_cache[54] = [
                  _createTextVNode$2(" 保存任务 ", -1)
                ]))]),
                _: 1
              }, 8, ["loading"]),
              _createVNode$3(_component_VBtn, {
                icon: "mdi-close",
                variant: "text",
                "aria-label": "关闭",
                onClick: closeDialog
              })
            ]),
            _: 1
          }),
          _createVNode$3(_component_VDivider),
          _createVNode$3(_component_VCardText, { class: "resourceflow-editor__body" }, {
            default: _withCtx$2(() => [
              _createVNode$3(_component_VForm, {
                ref_key: "formRef",
                ref: formRef,
                class: "resourceflow-editor__form",
                onSubmit: _withModifiers(saveTask, ["prevent"])
              }, {
                default: _withCtx$2(() => [
                  _createVNode$3(_component_VTabs, {
                    modelValue: activeTab.value,
                    "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => ((activeTab).value = $event)),
                    direction: _unref$2(display).mdAndUp.value ? 'vertical' : 'horizontal',
                    color: "primary",
                    class: "resourceflow-editor__tabs"
                  }, {
                    default: _withCtx$2(() => [
                      _createVNode$3(_component_VTab, {
                        value: "base",
                        "prepend-icon": "mdi-calendar-clock"
                      }, {
                        default: _withCtx$2(() => [...(_cache[55] || (_cache[55] = [
                          _createTextVNode$2("基础与调度", -1)
                        ]))]),
                        _: 1
                      }),
                      _createVNode$3(_component_VTab, {
                        value: "selection",
                        "prepend-icon": "mdi-filter-cog-outline"
                      }, {
                        default: _withCtx$2(() => [...(_cache[56] || (_cache[56] = [
                          _createTextVNode$2("选种规则", -1)
                        ]))]),
                        _: 1
                      }),
                      _createVNode$3(_component_VTab, {
                        value: "limits",
                        "prepend-icon": "mdi-gauge"
                      }, {
                        default: _withCtx$2(() => [...(_cache[57] || (_cache[57] = [
                          _createTextVNode$2("运行限额", -1)
                        ]))]),
                        _: 1
                      }),
                      _createVNode$3(_component_VTab, {
                        value: "delete",
                        "prepend-icon": "mdi-delete-clock-outline"
                      }, {
                        default: _withCtx$2(() => [...(_cache[58] || (_cache[58] = [
                          _createTextVNode$2("删种规则", -1)
                        ]))]),
                        _: 1
                      }),
                      _createVNode$3(_component_VTab, {
                        value: "advanced",
                        "prepend-icon": "mdi-tune-variant"
                      }, {
                        default: _withCtx$2(() => [...(_cache[59] || (_cache[59] = [
                          _createTextVNode$2("高级", -1)
                        ]))]),
                        _: 1
                      })
                    ]),
                    _: 1
                  }, 8, ["modelValue", "direction"]),
                  _createVNode$3(_component_VDivider, {
                    vertical: _unref$2(display).mdAndUp.value
                  }, null, 8, ["vertical"]),
                  _createVNode$3(_component_VWindow, {
                    modelValue: activeTab.value,
                    "onUpdate:modelValue": _cache[52] || (_cache[52] = $event => ((activeTab).value = $event)),
                    touch: false,
                    class: "resourceflow-editor__window"
                  }, {
                    default: _withCtx$2(() => [
                      _createVNode$3(_component_VWindowItem, { value: "base" }, {
                        default: _withCtx$2(() => [
                          _createElementVNode$3("section", _hoisted_1$3, [
                            _createElementVNode$3("header", _hoisted_2$3, [
                              _cache[61] || (_cache[61] = _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "任务身份"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "每个任务绑定一个站点和下载器")
                              ], -1)),
                              _createVNode$3(_component_VChip, {
                                size: "small",
                                color: "primary",
                                variant: "tonal"
                              }, {
                                default: _withCtx$2(() => [...(_cache[60] || (_cache[60] = [
                                  _createTextVNode$2("必填", -1)
                                ]))]),
                                _: 1
                              })
                            ]),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.name,
                                      "onUpdate:modelValue": _cache[1] || (_cache[1] = $event => ((localTask.value.name) = $event)),
                                      label: "任务名称",
                                      rules: [value => !!String(value || '').trim() || '请输入任务名称']
                                    }, null, 8, ["modelValue", "rules"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VSelect, {
                                      modelValue: localTask.value.site_id,
                                      "onUpdate:modelValue": _cache[2] || (_cache[2] = $event => ((localTask.value.site_id) = $event)),
                                      items: __props.sites,
                                      label: "站点",
                                      rules: [value => !!value || '请选择站点']
                                    }, null, 8, ["modelValue", "items", "rules"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VSelect, {
                                      modelValue: localTask.value.downloader,
                                      "onUpdate:modelValue": _cache[3] || (_cache[3] = $event => ((localTask.value.downloader) = $event)),
                                      items: __props.downloaders,
                                      label: "下载器",
                                      rules: [value => !!value || '请选择下载器']
                                    }, null, 8, ["modelValue", "items", "rules"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.save_path,
                                      "onUpdate:modelValue": _cache[4] || (_cache[4] = $event => ((localTask.value.save_path) = $event)),
                                      label: "保存目录",
                                      placeholder: "留空使用下载器默认目录"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            }),
                            _createElementVNode$3("div", _hoisted_3$3, [
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.enabled,
                                "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((localTask.value.enabled) = $event)),
                                label: "启用任务",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"]),
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.notify,
                                "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((localTask.value.notify) = $event)),
                                label: "发送通知",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"]),
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.spec_dedup_enabled,
                                "onUpdate:modelValue": _cache[7] || (_cache[7] = $event => ((localTask.value.spec_dedup_enabled) = $event)),
                                label: "共享下载审批",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"])
                            ]),
                            (localTask.value.spec_dedup_enabled)
                              ? (_openBlock$3(), _createBlock$2(_component_VBtn, {
                                  key: 0,
                                  "prepend-icon": "mdi-tune-variant",
                                  class: "editor-dedup-settings",
                                  variant: "text",
                                  size: "small",
                                  onClick: _cache[8] || (_cache[8] = $event => (emit('dedup-settings')))
                                }, {
                                  default: _withCtx$2(() => [...(_cache[62] || (_cache[62] = [
                                    _createTextVNode$2("设置全局去重规则", -1)
                                  ]))]),
                                  _: 1
                                }))
                              : _createCommentVNode$3("", true)
                          ]),
                          _createElementVNode$3("section", _hoisted_4$2, [
                            _cache[63] || (_cache[63] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "刷新计划"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "刷流刷新和下载状态检查分别调度")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.brush_interval,
                                      "onUpdate:modelValue": _cache[9] || (_cache[9] = $event => ((localTask.value.brush_interval) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "1",
                                      max: "1440",
                                      label: "刷流刷新周期（分钟）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.check_interval,
                                      "onUpdate:modelValue": _cache[10] || (_cache[10] = $event => ((localTask.value.check_interval) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "1",
                                      max: "1440",
                                      label: "状态检查周期（分钟）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.cron,
                                      "onUpdate:modelValue": _cache[11] || (_cache[11] = $event => ((localTask.value.cron) = $event)),
                                      label: "CRON 表达式",
                                      placeholder: "留空使用固定刷新周期"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.active_time_range,
                                      "onUpdate:modelValue": _cache[12] || (_cache[12] = $event => ((localTask.value.active_time_range) = $event)),
                                      label: "开启时间段",
                                      placeholder: "如 00:00-08:00"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            })
                          ]),
                          _createElementVNode$3("section", _hoisted_5$2, [
                            _cache[64] || (_cache[64] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "站点分享率控制"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "根据最新站点统计自动等待或恢复刷流")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VSwitch, {
                              modelValue: localTask.value.site_ratio_control,
                              "onUpdate:modelValue": _cache[13] || (_cache[13] = $event => ((localTask.value.site_ratio_control) = $event)),
                              label: "启用站点分享率控制",
                              color: "primary",
                              "hide-details": "",
                              inset: ""
                            }, null, 8, ["modelValue"]),
                            (localTask.value.site_ratio_control)
                              ? (_openBlock$3(), _createBlock$2(_component_VRow, { key: 0 }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VCol, {
                                      cols: "12",
                                      md: "6"
                                    }, {
                                      default: _withCtx$2(() => [
                                        _createVNode$3(_component_VTextField, {
                                          modelValue: localTask.value.site_ratio_target,
                                          "onUpdate:modelValue": _cache[14] || (_cache[14] = $event => ((localTask.value.site_ratio_target) = $event)),
                                          modelModifiers: { number: true },
                                          type: "number",
                                          min: "0.01",
                                          step: "0.01",
                                          label: "目标分享率",
                                          rules: [value => Number(value) > 0 || '请输入大于 0 的目标分享率']
                                        }, null, 8, ["modelValue", "rules"])
                                      ]),
                                      _: 1
                                    })
                                  ]),
                                  _: 1
                                }))
                              : _createCommentVNode$3("", true)
                          ])
                        ]),
                        _: 1
                      }),
                      _createVNode$3(_component_VWindowItem, { value: "selection" }, {
                        default: _withCtx$2(() => [
                          _createElementVNode$3("section", _hoisted_6$2, [
                            _cache[66] || (_cache[66] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "来源与促销"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "沿用站点列表页或 RSS 获取链路")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VSelect, {
                                      modelValue: localTask.value.freeleech,
                                      "onUpdate:modelValue": _cache[15] || (_cache[15] = $event => ((localTask.value.freeleech) = $event)),
                                      label: "促销",
                                      items: [
                        { title: '全部（包括普通）', value: '' },
                        { title: '免费', value: 'free' },
                        { title: '2X 免费', value: '2xfree' },
                      ]
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VSelect, {
                                      modelValue: localTask.value.hr,
                                      "onUpdate:modelValue": _cache[16] || (_cache[16] = $event => ((localTask.value.hr) = $event)),
                                      label: "排除 H&R",
                                      items: [
                        { title: '是', value: 'yes' },
                        { title: '否', value: 'no' },
                      ]
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            }),
                            _createElementVNode$3("div", _hoisted_7$2, [
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.rss_support,
                                "onUpdate:modelValue": _cache[17] || (_cache[17] = $event => ((localTask.value.rss_support) = $event)),
                                label: "使用 RSS",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"]),
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.except_subscribe,
                                "onUpdate:modelValue": _cache[18] || (_cache[18] = $event => ((localTask.value.except_subscribe) = $event)),
                                label: "排除订阅",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"]),
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.strict_subscribe_identification,
                                "onUpdate:modelValue": _cache[19] || (_cache[19] = $event => ((localTask.value.strict_subscribe_identification) = $event)),
                                label: "严格识别订阅别名",
                                disabled: !localTask.value.except_subscribe,
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue", "disabled"]),
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.site_hr_active,
                                "onUpdate:modelValue": _cache[20] || (_cache[20] = $event => ((localTask.value.site_hr_active) = $event)),
                                label: "全站 H&R",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"])
                            ]),
                            (localTask.value.except_subscribe && localTask.value.strict_subscribe_identification)
                              ? (_openBlock$3(), _createElementBlock$3("div", _hoisted_8$2, " 订阅识别失败时暂不添加新种，避免别名漏匹配。 "))
                              : _createCommentVNode$3("", true),
                            _createElementVNode$3("div", _hoisted_9$2, [
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.recent_episodes_only,
                                "onUpdate:modelValue": _cache[21] || (_cache[21] = $event => ((localTask.value.recent_episodes_only) = $event)),
                                class: "editor-recent-rule__switch",
                                label: "仅下载最近播出剧集",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"]),
                              (localTask.value.recent_episodes_only)
                                ? (_openBlock$3(), _createBlock$2(_component_VTextField, {
                                    key: 0,
                                    modelValue: localTask.value.recent_episodes_days,
                                    "onUpdate:modelValue": _cache[22] || (_cache[22] = $event => ((localTask.value.recent_episodes_days) = $event)),
                                    modelModifiers: { number: true },
                                    class: "editor-recent-rule__days",
                                    type: "number",
                                    min: "1",
                                    max: "365",
                                    step: "1",
                                    label: "最近播出天数",
                                    suffix: "天",
                                    "hide-details": ""
                                  }, null, 8, ["modelValue"]))
                                : _createCommentVNode$3("", true)
                            ]),
                            (legacyFilter.value)
                              ? (_openBlock$3(), _createElementBlock$3("div", _hoisted_10$2, " 当前沿用旧下载类型：" + _toDisplayString$3(localTask.value.download_types.map(value => legacyTypes[value] || value).join('、')), 1))
                              : _createCommentVNode$3("", true),
                            _createVNode$3(_component_VSelect, {
                              "model-value": localTask.value.download_categories || [],
                              items: categoryOptions.value,
                              label: "下载类型（MoviePilot 整理分类）",
                              "open-text": "打开 MoviePilot 整理分类",
                              "close-text": "关闭 MoviePilot 整理分类",
                              "no-data-text": "MoviePilot 暂无可用整理分类",
                              multiple: "",
                              chips: "",
                              "closable-chips": "",
                              clearable: "",
                              hint: legacyFilter.value ? '选择整理分类后将替换旧规则' : '留空不限制；选定后仅下载匹配整理分类的种子',
                              "persistent-hint": "",
                              "onUpdate:modelValue": _cache[23] || (_cache[23] = value => localTask.value.download_categories = value || [])
                            }, null, 8, ["model-value", "items", "hint"]),
                            (legacyFilter.value)
                              ? (_openBlock$3(), _createBlock$2(_component_VBtn, {
                                  key: 2,
                                  variant: "text",
                                  color: "primary",
                                  size: "small",
                                  onClick: _cache[24] || (_cache[24] = $event => (localTask.value.download_categories = []))
                                }, {
                                  default: _withCtx$2(() => [...(_cache[65] || (_cache[65] = [
                                    _createTextVNode$2("取消旧类型限制", -1)
                                  ]))]),
                                  _: 1
                                }))
                              : _createCommentVNode$3("", true)
                          ]),
                          _createElementVNode$3("section", _hoisted_11$2, [
                            _cache[67] || (_cache[67] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "候选过滤"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "范围字段支持单值或“最小值-最大值”")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.size,
                                      "onUpdate:modelValue": _cache[25] || (_cache[25] = $event => ((localTask.value.size) = $event)),
                                      label: "种子大小（GB）",
                                      placeholder: "10-80"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seeder,
                                      "onUpdate:modelValue": _cache[26] || (_cache[26] = $event => ((localTask.value.seeder) = $event)),
                                      label: "做种人数",
                                      placeholder: "1-10"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.pubtime,
                                      "onUpdate:modelValue": _cache[27] || (_cache[27] = $event => ((localTask.value.pubtime) = $event)),
                                      label: "发布时间（分钟）",
                                      placeholder: "5-120"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.timezone_offset,
                                      "onUpdate:modelValue": _cache[28] || (_cache[28] = $event => ((localTask.value.timezone_offset) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      label: "站点时区偏移（小时）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "8"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.include,
                                      "onUpdate:modelValue": _cache[29] || (_cache[29] = $event => ((localTask.value.include) = $event)),
                                      label: "包含规则",
                                      placeholder: "支持正则表达式"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, { cols: "12" }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.exclude,
                                      "onUpdate:modelValue": _cache[30] || (_cache[30] = $event => ((localTask.value.exclude) = $event)),
                                      label: "排除规则",
                                      placeholder: "支持正则表达式"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            })
                          ])
                        ]),
                        _: 1
                      }),
                      _createVNode$3(_component_VWindowItem, { value: "limits" }, {
                        default: _withCtx$2(() => [
                          _createElementVNode$3("section", _hoisted_12$2, [
                            _cache[68] || (_cache[68] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "新增任务上限"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "达到任一上限后停止为当前任务新增种子")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.disksize,
                                      "onUpdate:modelValue": _cache[31] || (_cache[31] = $event => ((localTask.value.disksize) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "保种体积（GB）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.maxdlcount,
                                      "onUpdate:modelValue": _cache[32] || (_cache[32] = $event => ((localTask.value.maxdlcount) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "同时下载任务数"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.maxupspeed,
                                      "onUpdate:modelValue": _cache[33] || (_cache[33] = $event => ((localTask.value.maxupspeed) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "总上传带宽（KB/s）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.maxdlspeed,
                                      "onUpdate:modelValue": _cache[34] || (_cache[34] = $event => ((localTask.value.maxdlspeed) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "总下载带宽（KB/s）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            })
                          ]),
                          _createElementVNode$3("section", _hoisted_13$2, [
                            _cache[69] || (_cache[69] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "单种限速"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "只作用于当前任务新添加的种子")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.up_speed,
                                      "onUpdate:modelValue": _cache[35] || (_cache[35] = $event => ((localTask.value.up_speed) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "上传限速（KB/s）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.dl_speed,
                                      "onUpdate:modelValue": _cache[36] || (_cache[36] = $event => ((localTask.value.dl_speed) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "下载限速（KB/s）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            })
                          ])
                        ]),
                        _: 1
                      }),
                      _createVNode$3(_component_VWindowItem, { value: "delete" }, {
                        default: _withCtx$2(() => [
                          _createElementVNode$3("section", _hoisted_14$2, [
                            _createElementVNode$3("header", _hoisted_15$2, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", _hoisted_16$2, _toDisplayString$3(__props.globalDynamicDelete ? '全局删种托管' : '删除模式'), 1),
                                _createElementVNode$3("div", _hoisted_17$2, _toDisplayString$3(__props.globalDynamicDelete ? '选择此任务是否参加全局阈值兜底淘汰' : '动态模式会在超过体积阈值后按现有算法托管删种'), 1)
                              ])
                            ]),
                            _createVNode$3(_component_VBtnToggle, {
                              modelValue: localTask.value.proxy_delete,
                              "onUpdate:modelValue": _cache[37] || (_cache[37] = $event => ((localTask.value.proxy_delete) = $event)),
                              mandatory: "",
                              color: "primary",
                              divided: ""
                            }, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VBtn, { value: false }, {
                                  default: _withCtx$2(() => [
                                    _createTextVNode$2(_toDisplayString$3(__props.globalDynamicDelete ? '不参与托管' : '按条件删除'), 1)
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VBtn, { value: true }, {
                                  default: _withCtx$2(() => [
                                    _createTextVNode$2(_toDisplayString$3(__props.globalDynamicDelete ? '参与全局托管' : '动态删种'), 1)
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            }, 8, ["modelValue"]),
                            (localTask.value.proxy_delete && !__props.globalDynamicDelete)
                              ? (_openBlock$3(), _createBlock$2(_component_VRow, { key: 0 }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VCol, { cols: "12" }, {
                                      default: _withCtx$2(() => [
                                        _createVNode$3(_component_VTextField, {
                                          modelValue: localTask.value.delete_size_range,
                                          "onUpdate:modelValue": _cache[38] || (_cache[38] = $event => ((localTask.value.delete_size_range) = $event)),
                                          label: "动态删种阈值（GB）",
                                          placeholder: "如 350-500"
                                        }, null, 8, ["modelValue"])
                                      ]),
                                      _: 1
                                    })
                                  ]),
                                  _: 1
                                }))
                              : _createCommentVNode$3("", true)
                          ]),
                          _createElementVNode$3("section", _hoisted_18$2, [
                            _cache[70] || (_cache[70] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "触发条件"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "普通模式满足任一条件即删除")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seed_time,
                                      "onUpdate:modelValue": _cache[39] || (_cache[39] = $event => ((localTask.value.seed_time) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "做种时间（小时）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.hr_seed_time,
                                      "onUpdate:modelValue": _cache[40] || (_cache[40] = $event => ((localTask.value.hr_seed_time) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "H&R 做种时间（小时）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seed_ratio,
                                      "onUpdate:modelValue": _cache[41] || (_cache[41] = $event => ((localTask.value.seed_ratio) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "分享率"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seed_size,
                                      "onUpdate:modelValue": _cache[42] || (_cache[42] = $event => ((localTask.value.seed_size) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "上传量（GB）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.download_time,
                                      "onUpdate:modelValue": _cache[43] || (_cache[43] = $event => ((localTask.value.download_time) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "下载超时（小时）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seed_inactivetime,
                                      "onUpdate:modelValue": _cache[44] || (_cache[44] = $event => ((localTask.value.seed_inactivetime) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "未活动时间（分钟）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "4"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.seed_avgspeed,
                                      "onUpdate:modelValue": _cache[45] || (_cache[45] = $event => ((localTask.value.seed_avgspeed) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "平均上传速度（KB/s）"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "8"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.delete_except_tags,
                                      "onUpdate:modelValue": _cache[46] || (_cache[46] = $event => ((localTask.value.delete_except_tags) = $event)),
                                      label: "删除排除标签"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            }),
                            _createVNode$3(_component_VSwitch, {
                              modelValue: localTask.value.del_no_free,
                              "onUpdate:modelValue": _cache[47] || (_cache[47] = $event => ((localTask.value.del_no_free) = $event)),
                              label: "删除促销过期的未完成下载",
                              color: "primary",
                              "hide-details": "",
                              inset: ""
                            }, null, 8, ["modelValue"])
                          ])
                        ]),
                        _: 1
                      }),
                      _createVNode$3(_component_VWindowItem, { value: "advanced" }, {
                        default: _withCtx$2(() => [
                          _createElementVNode$3("section", _hoisted_19$2, [
                            _cache[71] || (_cache[71] = _createElementVNode$3("header", { class: "editor-section__head" }, [
                              _createElementVNode$3("div", null, [
                                _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "下载器适配"),
                                _createElementVNode$3("div", { class: "text-body-2 text-medium-emphasis" }, "保留原有分类、提示跳过和自动归档能力")
                              ])
                            ], -1)),
                            _createVNode$3(_component_VRow, null, {
                              default: _withCtx$2(() => [
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.qb_category,
                                      "onUpdate:modelValue": _cache[48] || (_cache[48] = $event => ((localTask.value.qb_category) = $event)),
                                      label: "qBittorrent 分类"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, {
                                  cols: "12",
                                  md: "6"
                                }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: localTask.value.auto_archive_days,
                                      "onUpdate:modelValue": _cache[49] || (_cache[49] = $event => ((localTask.value.auto_archive_days) = $event)),
                                      modelModifiers: { number: true },
                                      type: "number",
                                      min: "0",
                                      label: "自动归档天数"
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                }),
                                _createVNode$3(_component_VCol, { cols: "12" }, {
                                  default: _withCtx$2(() => [
                                    _createVNode$3(_component_VTextField, {
                                      modelValue: downloaderTag.value,
                                      "onUpdate:modelValue": _cache[50] || (_cache[50] = $event => ((downloaderTag).value = $event)),
                                      label: "下载器标签（可选）",
                                      placeholder: "默认：资源刷流-站点名",
                                      hint: "下载器中的种子标签，留空自动使用「资源刷流-站点名」；同一站点存在多个任务时请设置为不同标签",
                                      "persistent-hint": ""
                                    }, null, 8, ["modelValue"])
                                  ]),
                                  _: 1
                                })
                              ]),
                              _: 1
                            }),
                            _createElementVNode$3("div", _hoisted_20$2, [
                              _createVNode$3(_component_VSwitch, {
                                modelValue: localTask.value.site_skip_tips,
                                "onUpdate:modelValue": _cache[51] || (_cache[51] = $event => ((localTask.value.site_skip_tips) = $event)),
                                label: "自动跳过下载提示",
                                color: "primary",
                                "hide-details": "",
                                inset: ""
                              }, null, 8, ["modelValue"])
                            ])
                          ])
                        ]),
                        _: 1
                      })
                    ]),
                    _: 1
                  }, 8, ["modelValue"]),
                  _createVNode$3(_component_VSheet, {
                    tag: "aside",
                    class: "resourceflow-editor__summary"
                  }, {
                    default: _withCtx$2(() => [
                      _cache[81] || (_cache[81] = _createElementVNode$3("div", { class: "text-subtitle-1 font-weight-medium" }, "配置摘要", -1)),
                      _createElementVNode$3("dl", null, [
                        _createElementVNode$3("div", null, [
                          _cache[72] || (_cache[72] = _createElementVNode$3("dt", null, "站点", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(siteName.value), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[73] || (_cache[73] = _createElementVNode$3("dt", null, "下载器", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.downloader || '未选择'), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[74] || (_cache[74] = _createElementVNode$3("dt", null, "刷新", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(scheduleText.value), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[75] || (_cache[75] = _createElementVNode$3("dt", null, "检查", -1)),
                          _createElementVNode$3("dd", null, "每 " + _toDisplayString$3(localTask.value.check_interval || 5) + " 分钟", 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[76] || (_cache[76] = _createElementVNode$3("dt", null, "时段", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.active_time_range || '全天'), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[77] || (_cache[77] = _createElementVNode$3("dt", null, "目标分享率", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.site_ratio_control ? localTask.value.site_ratio_target || '未设置' : '关闭'), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[78] || (_cache[78] = _createElementVNode$3("dt", null, "促销", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.freeleech === '2xfree' ? '2X 免费' : localTask.value.freeleech === 'free' ? '免费' : '全部'), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[79] || (_cache[79] = _createElementVNode$3("dt", null, "保种上限", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.disksize ? `${localTask.value.disksize} GB` : '不限'), 1)
                        ]),
                        _createElementVNode$3("div", null, [
                          _cache[80] || (_cache[80] = _createElementVNode$3("dt", null, "删除", -1)),
                          _createElementVNode$3("dd", null, _toDisplayString$3(localTask.value.proxy_delete ? '动态删种' : '按条件删除'), 1)
                        ])
                      ])
                    ]),
                    _: 1
                  })
                ]),
                _: 1
              }, 512)
            ]),
            _: 1
          })
        ]),
        _: 1
      })
    ]),
    _: 1
  }, 8, ["model-value", "fullscreen"]))
}
}

};
const TaskEditorDialog = /*#__PURE__*/_export_sfc(_sfc_main$3, [['__scopeId',"data-v-2b3afb42"]]);

const {resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,openBlock:_openBlock$2,createElementBlock:_createElementBlock$2,createCommentVNode:_createCommentVNode$2,toDisplayString:_toDisplayString$2,createElementVNode:_createElementVNode$2} = await importShared('vue');


const _hoisted_1$2 = { class: "shared-settings__pagination" };
const _hoisted_2$2 = {
  key: 0,
  class: "shared-settings__pagination-control"
};
const _hoisted_3$2 = { class: "shared-settings__total text-caption text-medium-emphasis" };


const _sfc_main$2 = {
  __name: 'SharedRecordPagination',
  props: {
  modelValue: { type: Number, required: true },
  total: { type: Number, required: true },
},
  emits: ['update:modelValue'],
  setup(__props, { emit: __emit }) {


const emit = __emit;

return (_ctx, _cache) => {
  const _component_VPagination = _resolveComponent$2("VPagination");

  return (_openBlock$2(), _createElementBlock$2("div", _hoisted_1$2, [
    (__props.total > 20)
      ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_2$2, [
          _createVNode$2(_component_VPagination, {
            "model-value": __props.modelValue,
            length: Math.ceil(__props.total / 20),
            "total-visible": 3,
            "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => (emit('update:modelValue', $event)))
          }, null, 8, ["model-value", "length"])
        ]))
      : _createCommentVNode$2("", true),
    _createElementVNode$2("span", _hoisted_3$2, "共 " + _toDisplayString$2(__props.total) + " 条", 1)
  ]))
}
}

};
const SharedRecordPagination = /*#__PURE__*/_export_sfc(_sfc_main$2, [['__scopeId',"data-v-4485a688"]]);

const specLabels = { resolution: '分辨率', effects: '特效', fps: '帧率', size: '大小' };
// Hidden specs still distinguish different versions when aggregating files.
const qualityKeys = ['resolution', 'effects', 'codec', 'source', 'fps'];

function formatFrameRate(value) {
  const numeric = typeof value === 'number' ? value : Number.parseFloat(String(value));
  return Number.isFinite(numeric) ? `${Math.round(numeric)} FPS` : `${value} FPS`
}

function episodeLabel(row) {
  if (row.media_type === 'movie') return '电影'
  if (!Number.isInteger(row.season)) return '季集待确认'
  const episodes = [...new Set((row.episodes || []).filter(Number.isInteger))].sort((a, b) => a - b);
  const groups = [];
  for (const episode of episodes) {
    const last = groups.at(-1);
    if (last && episode === last[1] + 1) last[1] = episode;
    else groups.push([episode, episode]);
  }
  const pad = value => String(value).padStart(2, '0');
  return `S${pad(row.season)}${groups.map(([first, last]) =>
    `E${pad(first)}${first === last ? '' : `-${pad(last)}`}`).join(',')}`
}

function releaseDetails(row, { omit = [], order, showUnknownSize = false } = {}) {
  const identity = [row.media_title, episodeLabel(row), row.tmdb_id ? `TMDB ${row.tmdb_id}` : '身份待确认'];
  const specKeys = order || Object.keys(specLabels);
  const specs = specKeys.filter(key => !omit.includes(key)).flatMap(key => {
    const label = specLabels[key];
    const value = row.specs?.[key];
    if (value === undefined || value === null || value === '') {
      return key === 'size' && showUnknownSize ? ['大小 未知'] : []
    }
    return [`${label} ${key === 'size' ? formatBytes(value) : key === 'fps' ? formatFrameRate(value) : value}`]
  });
  return [...identity.filter(Boolean), ...specs].join(' · ')
}

function uniqueMediaValues(row, key, format = value => value) {
  const values = (row.files || []).map(file => file?.[key]).filter(value => value !== undefined && value !== null && value !== '');
  if (!values.length && row[key] !== undefined && row[key] !== null && row[key] !== '') values.push(row[key]);
  return [...new Set(values.map(format))].filter(Boolean).join('、')
}

function requestMediaCategory(row) {
  return [...new Set([
    ...uniqueMediaValues(row, 'media_category').split('、'),
    ...(row.media_categories || []),
  ].filter(Boolean))].join('、')
}

function requestPriorityLevels(row) {
  return [...new Set([
    ...uniqueMediaValues(row, 'priority_level', value => Number.isInteger(value) ? `P${value}` : '').split('、'),
    ...(row.priority_levels || []).map(value => Number.isInteger(value) ? `P${value}` : ''),
  ].filter(Boolean))].join('、')
}

function mediaSummaries(row, { omit = [], order, showUnknownSize = false } = {}) {
  const groups = new Map();
  for (const [index, file] of (row.files || []).entries()) {
    const identity = file.tmdb_id || `${file.media_source || ''}:${file.media_id || `unknown-${index}`}`;
    const key = JSON.stringify([file.media_type, identity, file.season]);
    if (!groups.has(key)) groups.set(key, []);
    const matching = groups.get(key).find(group => qualityKeys.every(field => {
      const current = file.specs?.[field];
      const known = group.file.specs?.[field];
      return current === undefined || current === null || current === ''
        || known === undefined || known === null || known === '' || current === known
    }));
    const group = matching || { file: { ...file, specs: { ...file.specs } }, episodes: new Set(), sizes: new Map() };
    if (!matching) groups.get(key).push(group);
    for (const field of qualityKeys) {
      const value = file.specs?.[field];
      if (group.file.specs[field] === undefined || group.file.specs[field] === null || group.file.specs[field] === '') {
        if (value !== undefined && value !== null && value !== '') group.file.specs[field] = value;
      }
    }
    for (const episode of file.episodes || []) group.episodes.add(episode);
    if (!group.file.media_title && file.media_title) group.file.media_title = file.media_title;
    // A physical multi-episode file contributes its size once, not once per episode.
    const physicalFile = file.path || file.file_id || file.id || index;
    const size = file.specs?.size;
    const validSize = typeof size === 'number' && Number.isFinite(size) && size > 0;
    if (!group.sizes.has(physicalFile)) group.sizes.set(physicalFile, { size: null, conflict: false });
    const physicalSize = group.sizes.get(physicalFile);
    if (validSize && !physicalSize.conflict) {
      if (physicalSize.size === null) physicalSize.size = size;
      else if (physicalSize.size !== size) {
        physicalSize.size = null;
        physicalSize.conflict = true;
      }
    }
  }
  const summaries = [...groups.values()].flat().map(group => {
    const sizes = [...group.sizes.values()].map(item => item.size);
    const total = sizes.every(value => value !== null) ? sizes.reduce((sum, value) => sum + value, 0) : null;
    const size = Number.isFinite(total) && total > 0 ? total : null;
    return releaseDetails({
      ...group.file, episodes: [...group.episodes], specs: { ...group.file.specs, size },
    }, { omit, order, showUnknownSize })
  });
  return [...new Set(summaries)]
}

function requestMediaSummaries(row) {
  return mediaSummaries(row, { showUnknownSize: true })
}

function sharedRecordMediaSummaries(row) {
  return mediaSummaries({ files: row.files?.length ? row.files : [row] }, {
    showUnknownSize: true,
  })
}

function rowsByMediaSummary(items, summarize, idField) {
  return items.flatMap(row => {
    const summaries = summarize(row);
    const id = row[idField] || 'record';
    if (summaries.length <= 1) {
      return [{ ...row, displayKey: id, mediaSummaries: summaries }]
    }
    return summaries.map((summary, index) => ({
      ...row, displayKey: `${id}:${index}`, mediaSummaries: [summary],
    }))
  })
}

function uniqueRequestRows(items) {
  const requests = new Map();
  for (const row of items) {
    if (!row.request_id) continue
    const previous = requests.get(row.request_id);
    if (!previous || Number(row.updated || 0) > Number(previous.updated || 0)) {
      requests.set(row.request_id, row);
    }
  }
  return [...requests.values()]
}

function claimLinkSummary(row) {
  const [first, ...rest] = new Set((row.claim_links || []).filter(Boolean));
  return first ? `${first}${rest.length ? ` 等${rest.length + 1}个` : ''}` : ''
}

function rejectionSummaries(row) {
  const reasons = new Map();
  for (const item of row.rejected || []) {
    const reason = item.reason || '';
    const status = reason === '同规格已占位或已完成'
      ? ['reserved', 'queued'].includes(item.state) ? '命中记录：正在下载' : '命中记录：已完成'
      : '';
    if (!reason && !item.owner) continue
    const key = JSON.stringify([status, reason]);
    if (!reasons.has(key)) reasons.set(key, { status, reason, owners: new Set() });
    if (item.owner) reasons.get(key).owners.add(item.owner);
  }
  const summaries = [...reasons.values()].map(({ status, reason, owners }) =>
    [status, owners.size ? `下载方：${[...owners].join('、')}` : '', reason && !status ? reason : '']
      .filter(Boolean).join(' · '));
  if (row.phase === 'rejected' && row.error && ![...reasons.values()].some(item => item.reason)) {
    summaries.push(row.error);
  }
  return summaries
}

const {unref:_unref$1,toDisplayString:_toDisplayString$1,createTextVNode:_createTextVNode$1,resolveComponent:_resolveComponent$1,withCtx:_withCtx$1,openBlock:_openBlock$1,createBlock:_createBlock$1,createCommentVNode:_createCommentVNode$1,createVNode:_createVNode$1,createElementVNode:_createElementVNode$1,createElementBlock:_createElementBlock$1,Fragment:_Fragment$1,normalizeClass:_normalizeClass$1,renderList:_renderList$1} = await importShared('vue');


const _hoisted_1$1 = { class: "shared-settings__grid shared-settings__grid--switches" };
const _hoisted_2$1 = { class: "shared-settings__grid shared-settings__grid--identity" };
const _hoisted_3$1 = {
  key: 1,
  class: "shared-settings__subsection"
};
const _hoisted_4$1 = {
  key: 0,
  class: "shared-settings__grid shared-settings__grid--health"
};
const _hoisted_5$1 = {
  key: 1,
  class: "shared-settings__grid shared-settings__grid--coordinator"
};
const _hoisted_6$1 = { class: "shared-settings__coordinator-left" };
const _hoisted_7$1 = {
  key: 2,
  class: "shared-settings__status shared-settings__status--inline"
};
const _hoisted_8$1 = {
  key: 2,
  class: "shared-settings__grid shared-settings__grid--remote"
};
const _hoisted_9$1 = {
  key: 4,
  class: "shared-settings__credentials"
};
const _hoisted_10$1 = { class: "shared-settings__grid shared-settings__grid--token" };
const _hoisted_11$1 = { class: "shared-settings__status" };
const _hoisted_12$1 = {
  key: 1,
  class: "shared-settings__records"
};
const _hoisted_13$1 = {
  key: 0,
  class: "text-body-2 text-medium-emphasis"
};
const _hoisted_14$1 = { class: "shared-settings__record-head" };
const _hoisted_15$1 = {
  key: 0,
  class: "shared-settings__heading"
};
const _hoisted_16$1 = { key: 1 };
const _hoisted_17$1 = ["data-tone"];
const _hoisted_18$1 = { class: "shared-settings__meta text-caption" };
const _hoisted_19$1 = { key: 0 };
const _hoisted_20$1 = { key: 1 };
const _hoisted_21$1 = { key: 2 };
const _hoisted_22$1 = { key: 3 };
const _hoisted_23$1 = { key: 4 };
const _hoisted_24$1 = {
  key: 0,
  class: "shared-settings__release-reason text-body-2"
};
const _hoisted_25$1 = {
  key: 3,
  class: "shared-settings__error text-body-2"
};
const _hoisted_26$1 = { class: "shared-settings__ids" };
const _hoisted_27$1 = { class: "shared-settings__id text-caption" };
const _hoisted_28$1 = {
  key: 0,
  class: "shared-settings__id text-caption"
};
const _hoisted_29$1 = {
  key: 2,
  class: "shared-settings__records"
};
const _hoisted_30$1 = {
  key: 0,
  class: "text-body-2 text-medium-emphasis"
};
const _hoisted_31$1 = { class: "shared-settings__record-head" };
const _hoisted_32$1 = { class: "shared-settings__heading" };
const _hoisted_33$1 = ["data-tone"];
const _hoisted_34$1 = { class: "shared-settings__torrent-title" };
const _hoisted_35$1 = { class: "shared-settings__meta shared-settings__claim-meta text-caption" };
const _hoisted_36$1 = { key: 0 };
const _hoisted_37$1 = { key: 1 };
const _hoisted_38$1 = { key: 2 };
const _hoisted_39$1 = { class: "shared-settings__claim-owner" };
const _hoisted_40$1 = { class: "shared-settings__ids" };
const _hoisted_41$1 = { class: "shared-settings__id text-caption" };
const _hoisted_42$1 = {
  key: 0,
  class: "shared-settings__id text-caption"
};

const {computed: computed$1,onMounted: onMounted$1,onUnmounted: onUnmounted$1,ref: ref$1,watch: watch$1} = await importShared('vue');


const _sfc_main$1 = {
  __name: 'SharedSettingsPanel',
  props: {
  api: { type: Object, required: true },
  pluginBase: { type: String, required: true },
  mode: { type: String, default: 'records' },
  recordTab: { type: String, default: 'requests' },
  hidePriorityFilterRecords: { type: Boolean, default: false },
},
  emits: ['host-change', 'role-change', 'policy-synced', 'loading-change', 'test-result'],
  setup(__props, { expose: __expose, emit: __emit }) {

const props = __props;
const emit = __emit;
const state = ref$1({ requests: [], records: [] });
const draft = ref$1({
  enabled: false, host_coordinator: false, group: 'resources',
  instance_label: '我的资源刷流', https_listener: false,
  https_host: '', https_authority_id: '', https_token: '', https_proxy: '', https_peers: '',
});
const busy = ref$1(false);
const ready = ref$1(false);
const canTest = computed$1(() => Boolean(state.value.https_token_configured &&
  (state.value.host_coordinator ? state.value.https_running : state.value.https_host && state.value.https_authority_id)));
const error = ref$1('');
const recordRows = ref$1({ items: [], total: 0 });
const requestRows = computed$1(() => rowsByMediaSummary(
  uniqueRequestRows(recordRows.value.items), requestMediaSummaries, 'request_id',
).map(row => ({ ...row, rejectionSummaries: rejectionSummaries(row), claimSummary: claimLinkSummary(row) })));
const sharedRecordRows = computed$1(() => rowsByMediaSummary(
  recordRows.value.items, sharedRecordMediaSummaries, 'id',
));
const recordPage = ref$1(1);
const recordsLoading = ref$1(false);
const releaseBusyId = ref$1('');
const recordFilters = ref$1({
  requests: { query: '', owner: '', media_category: '', site_name: '', status: '' },
  records: { query: '', owner: '', media_category: '', site_name: '', status: '' },
});
const activeFilter = computed$1(() => recordFilters.value[props.recordTab]);
const ownerOptions = computed$1(() => {
  const owners = new Set(recordRows.value.owners || []);
  if (activeFilter.value?.owner) owners.add(activeFilter.value.owner);
  return [
    { value: '', title: '全部下载方' },
    ...[...owners].filter(Boolean).sort((a, b) => a.localeCompare(b, 'zh-CN'))
      .map(value => ({ value, title: value })),
  ]
});
const categoryOptions = computed$1(() => {
  const categories = new Set(recordRows.value.category_options || []);
  if (activeFilter.value?.media_category) categories.add(activeFilter.value.media_category);
  return [
    { value: '', title: '全部类别' },
    ...[...categories].filter(Boolean).sort((a, b) => a.localeCompare(b, 'zh-CN'))
      .map(value => ({ value, title: value })),
  ]
});
const siteOptions = computed$1(() => {
  const sites = new Set(recordRows.value.site_options || []);
  if (activeFilter.value?.site_name) sites.add(activeFilter.value.site_name);
  return [
    { value: '', title: '全部站点' },
    ...[...sites].filter(Boolean).sort((a, b) => a.localeCompare(b, 'zh-CN'))
      .map(value => ({ value, title: value })),
  ]
});
let searchTimer;
let recordsGeneration = 0;
const phaseNames = {
  requesting: '等待审批', reserved: '已获准', adding: '暂停添加中', awaiting_start: '等待入队确认',
  awaiting_upgrade_pause: '等待远端低档暂停',
  awaiting_qb_files: '等待 QB 文件清单', timeout_cancel_pending: '超时取消中', slow_cancel_pending: '低速处理中',
  queued: '已入队', completed: '已完成', released: '已释放', rejected: '已过滤', uncertain: '待核验',
};
const phaseColors = {
  requesting: 'info', reserved: 'success', adding: 'info', awaiting_start: 'warning',
  awaiting_upgrade_pause: 'warning', awaiting_qb_files: 'warning',
  queued: 'info', timeout_cancel_pending: 'warning', slow_cancel_pending: 'warning',
  completed: 'success', released: 'secondary', rejected: 'error', uncertain: 'warning',
};
const phaseIcons = {
  requesting: 'mdi-clock-outline', reserved: 'mdi-check-circle-outline', adding: 'mdi-clock-outline',
  awaiting_start: 'mdi-clock-outline', awaiting_upgrade_pause: 'mdi-pause-circle-outline',
  awaiting_qb_files: 'mdi-clock-outline', timeout_cancel_pending: 'mdi-clock-alert-outline',
  slow_cancel_pending: 'mdi-speedometer-slow',
  queued: 'mdi-check-circle-outline', completed: 'mdi-check-circle-outline',
  released: 'mdi-minus-circle-outline', rejected: 'mdi-close-circle-outline', uncertain: 'mdi-help-circle-outline',
};
const showSharedNotice = message => Boolean(message) &&
  !message.includes('不能回退已完成或已释放的占位');
const showSharedWarning = message => showSharedNotice(message) &&
  !message.includes('启动前核验发现同规格资源已完成，保持暂停，不重复下载');
const showSharedError = showSharedNotice;
const statusOptions = computed$1(() => [
  { value: '', title: '全部状态' },
  ...(props.recordTab === 'requests'
    ? ['completed', 'queued', 'uncertain', 'released', 'rejected']
    : ['reserved', 'queued', 'completed', 'released'])
    .map(value => ({ value, title: phaseNames[value] })),
]);

async function loadRecords() {
  if (props.mode !== 'records' || !activeFilter.value) return
  clearTimeout(searchTimer);
  const generation = ++recordsGeneration;
  recordsLoading.value = true;
  error.value = '';
  const params = new URLSearchParams({
    kind: props.recordTab, query: activeFilter.value.query || '',
    media_category: activeFilter.value.media_category || '', site_name: activeFilter.value.site_name || '',
    status: activeFilter.value.status || '',
    page: String(recordPage.value), page_size: '20',
  });
  if (props.recordTab === 'records') params.set('owner', activeFilter.value.owner || '');
  if (props.recordTab === 'requests' && props.hidePriorityFilterRecords) {
    params.set('hide_priority', 'true');
  }
  try {
    const data = unwrapResponse(await props.api.get(`${props.pluginBase}/shared/records?${params}`));
    if (generation !== recordsGeneration) return
    recordRows.value = data || { items: [], total: 0 };
    recordPage.value = data?.page || 1;
  } catch (failure) {
    if (generation === recordsGeneration) error.value = failure?.message || '读取共享记录失败';
  } finally {
    if (generation === recordsGeneration) recordsLoading.value = false;
  }
}

function timestamp(value) {
  if (!value) return '-'
  const date = new Date(Number(value) * 1000);
  if (Number.isNaN(date.getTime())) return '-'
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
    hourCycle: 'h23',
  }).format(date)
}

function requestSummary(row) {
  const approved = Number(row.approved || 0);
  const rejected = row.rejected?.length || 0;
  const completed = Number(row.completed || 0);
  if (row.phase === 'rejected') return `${phaseNames.rejected}（${rejected || row.file_count || 0}）`
  if (row.phase === 'queued' || row.phase === 'awaiting_start') return `已入队（${approved}）`
  if (row.phase === 'completed') return `已完成（${completed || approved}）`
  if (['reserved', 'adding'].includes(row.phase)) return `已批准（${approved}）`
  return phaseNames[row.phase] || row.phase
}

function sharedRecordStateLabel(row) {
  const states = Object.entries(row.state_counts || {});
  if (states.length > 1) {
    return states.map(([state, count]) => `${phaseNames[state] || state}（${count}）`).join('、')
  }
  return phaseNames[row.state] || row.state
}

function sharedRecordIds(row) {
  const ids = row.claim_ids || [row.id];
  return ids.length > 1 ? `${ids[0]} 等${ids.length}个` : ids[0]
}

function sharedRecordOwner(row) {
  return (row.labels || [row.label]).filter(Boolean).join('、') || '-'
}

async function load(reset = false) {
  // Status and records are independent endpoints; start them together so the
  // first view does not wait for the status request before showing records.
  const recordsPromise = props.mode === 'records' ? loadRecords() : Promise.resolve();
  const statusQuery = props.mode === 'records' ? '?summary_only=true' : '';
  const data = unwrapResponse(await props.api.get(`${props.pluginBase}/shared/status${statusQuery}`));
  state.value = data;
  ready.value = true;
  if (props.mode === 'settings') {
    emit('role-change', { enabled: Boolean(data.enabled), host_coordinator: Boolean(data.host_coordinator) });
  }
  if (props.mode === 'records') emit('host-change', Boolean(data.host_coordinator || data.enabled));
  if (reset) draft.value = {
    enabled: Boolean(data.enabled), host_coordinator: Boolean(data.host_coordinator),
    group: data.group || 'resources', instance_label: data.instance_label || '我的资源刷流',
    https_listener: Boolean(data.https_listener), https_host: data.https_host || '',
    https_authority_id: data.https_authority_id || '', https_token: '',
    https_proxy: data.https_proxy || '',
    https_peers: (data.https_peers || []).map(peer => `${peer.instance_id} ${peer.sender} ${peer.token_hash}`).join('\n'),
  };
  await recordsPromise;
}

async function perform(action) {
  busy.value = true;
  error.value = '';
  try { await action(); } catch (failure) { error.value = failure?.message || '共享审批操作失败'; }
  finally { busy.value = false; }
}

async function confirmRelease(row) {
  if (releaseBusyId.value) return
  releaseBusyId.value = row.request_id;
  error.value = '';
  try {
    unwrapResponse(await props.api.post(`${props.pluginBase}/shared/release-confirm`, {
      request_id: row.request_id,
    }));
    await loadRecords();
  } catch (failure) {
    error.value = failure?.message || '复核下载器任务失败，未释放占位';
  } finally {
    releaseBusyId.value = '';
  }
}

async function save() {
  busy.value = true;
  error.value = '';
  try {
    if (!ready.value) throw new Error('共享连接尚未加载，请关闭后重新打开全局设置')
    const payload = { ...draft.value };
    if (!payload.https_token) delete payload.https_token;
    payload.https_peers = draft.value.https_peers.split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => {
      const [instance_id, rawSender, token_hash, extra] = line.split(/\s+/);
      const sender = Number(rawSender);
      if (extra || !/^[a-f0-9]{32}$/.test(instance_id) || !/^\d+$/.test(rawSender)
        || !Number.isSafeInteger(sender) || sender <= 0 || !/^[a-f0-9]{64}$/.test(token_hash)) {
        throw new Error('私网设备格式无效：每行填写实例 ID、账本所有者数字 ID、密钥 SHA-256 指纹')
      }
      return { instance_id, sender, token_hash }
    });
    unwrapResponse(await props.api.post(`${props.pluginBase}/shared/settings`, payload));
    await load(true);
    return state.value
  } catch (failure) {
    error.value = failure?.message || '共享连接保存失败';
    throw failure
  } finally { busy.value = false; }
}

async function test() {
  busy.value = true;
  error.value = '';
  try {
    state.value = unwrapResponse(await props.api.post(`${props.pluginBase}/shared/test`, {}));
    emit('policy-synced');
    emit('test-result', { success: true, type: 'success', message: '审批连接测试成功，规则版本已同步' });
    return state.value
  } catch (failure) {
    const message = failure?.message || '审批连接测试失败';
    emit('test-result', { success: false, type: 'error', message: `审批连接测试失败：${message}` });
    return null
  } finally {
    busy.value = false;
  }
}

onMounted$1(() => perform(() => load(true)));
watch$1(() => draft.value.host_coordinator, value => {
  if (props.mode === 'settings') emit('host-change', value);
}, { immediate: true });
watch$1(() => [draft.value.enabled, draft.value.host_coordinator], ([enabled, host_coordinator]) => {
  if (props.mode === 'settings') emit('role-change', { enabled, host_coordinator });
}, { immediate: true });
watch$1(recordsLoading, value => emit('loading-change', value), { immediate: true });
watch$1(() => [props.recordTab, activeFilter.value?.query, activeFilter.value?.owner,
  activeFilter.value?.media_category, activeFilter.value?.site_name,
  activeFilter.value?.status, props.hidePriorityFilterRecords], (values, previous) => {
  if (props.mode !== 'records') return
  clearTimeout(searchTimer);
  recordsGeneration += 1;
  // Keep the previous page visible while the next response is in flight.
  // Clearing it here caused the dialog to collapse and visibly jump on every
  // search, tab switch, and periodic refresh.
  recordsLoading.value = Boolean(activeFilter.value);
  recordPage.value = 1;
  if (!activeFilter.value) return
  const delay = values[0] === previous[0] && values[2] === previous[2]
    && values[3] === previous[3] && values[4] === previous[4] && values[5] === previous[5] ? 300 : 0;
  searchTimer = setTimeout(loadRecords, delay);
});
onUnmounted$1(() => { clearTimeout(searchTimer); recordsGeneration += 1; });
__expose({ save, test, ready, busy, canTest, refresh: () => perform(() => load()) });

return (_ctx, _cache) => {
  const _component_VAlert = _resolveComponent$1("VAlert");
  const _component_VSwitch = _resolveComponent$1("VSwitch");
  const _component_VTextField = _resolveComponent$1("VTextField");
  const _component_VTextarea = _resolveComponent$1("VTextarea");
  const _component_VSelect = _resolveComponent$1("VSelect");
  const _component_VIcon = _resolveComponent$1("VIcon");
  const _component_VBtn = _resolveComponent$1("VBtn");

  return (_openBlock$1(), _createElementBlock$1("section", {
    class: _normalizeClass$1(["shared-settings", { 'shared-settings--compact': __props.mode === 'settings' }])
  }, [
    (_unref$1(showSharedError)(error.value))
      ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
          key: 0,
          type: "error",
          variant: "tonal",
          density: "compact"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$1(error.value), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (showSharedWarning(state.value.last_error))
      ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
          key: 1,
          type: "warning",
          variant: "tonal",
          density: "compact"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$1(state.value.last_error), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (state.value.integrity_error)
      ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
          key: 2,
          type: "error",
          variant: "tonal",
          density: "compact"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$1(state.value.integrity_error), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (state.value.link_audit_warning)
      ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
          key: 3,
          type: "warning",
          variant: "tonal",
          density: "compact"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(_toDisplayString$1(state.value.link_audit_warning), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (state.value.history_sync?.pending)
      ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
          key: 4,
          type: "warning",
          variant: "tonal",
          density: "compact"
        }, {
          default: _withCtx$1(() => [
            _createTextVNode$1(" 历史完成证据待同步：" + _toDisplayString$1(state.value.history_sync.pending) + " 条；同步确认前暂缓新增下载。 ", 1)
          ]),
          _: 1
        }))
      : _createCommentVNode$1("", true),
    (__props.mode === 'settings')
      ? (_openBlock$1(), _createElementBlock$1(_Fragment$1, { key: 5 }, [
          (state.value.https_listener_error)
            ? (_openBlock$1(), _createBlock$1(_component_VAlert, {
                key: 0,
                type: "warning",
                variant: "tonal",
                density: "compact"
              }, {
                default: _withCtx$1(() => [
                  _createTextVNode$1(_toDisplayString$1(state.value.https_listener_error), 1)
                ]),
                _: 1
              }))
            : _createCommentVNode$1("", true),
          _createElementVNode$1("div", _hoisted_1$1, [
            _createVNode$1(_component_VSwitch, {
              modelValue: draft.value.enabled,
              "onUpdate:modelValue": _cache[0] || (_cache[0] = $event => ((draft.value.enabled) = $event)),
              label: "启用共享下载审批",
              color: "primary",
              density: "compact",
              "hide-details": "",
              inset: ""
            }, null, 8, ["modelValue"]),
            _createVNode$1(_component_VSwitch, {
              modelValue: draft.value.host_coordinator,
              "onUpdate:modelValue": _cache[1] || (_cache[1] = $event => ((draft.value.host_coordinator) = $event)),
              label: "在本机运行协调端",
              color: "primary",
              density: "compact",
              "hide-details": "",
              inset: ""
            }, null, 8, ["modelValue"])
          ]),
          _createElementVNode$1("div", _hoisted_2$1, [
            _createVNode$1(_component_VTextField, {
              modelValue: draft.value.group,
              "onUpdate:modelValue": _cache[2] || (_cache[2] = $event => ((draft.value.group) = $event)),
              label: "共享组",
              density: "comfortable",
              "hide-details": ""
            }, null, 8, ["modelValue"]),
            _createVNode$1(_component_VTextField, {
              modelValue: draft.value.instance_label,
              "onUpdate:modelValue": _cache[3] || (_cache[3] = $event => ((draft.value.instance_label) = $event)),
              label: "本机名称",
              maxlength: "80",
              density: "comfortable",
              "hide-details": ""
            }, null, 8, ["modelValue"]),
            _createVNode$1(_component_VTextField, {
              "model-value": state.value.instance_id || '-',
              label: "本机实例 ID",
              class: "shared-settings__instance",
              readonly: "",
              density: "comfortable",
              "hide-details": ""
            }, null, 8, ["model-value"])
          ]),
          (draft.value.host_coordinator)
            ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_3$1, [
                _createVNode$1(_component_VSwitch, {
                  modelValue: draft.value.https_listener,
                  "onUpdate:modelValue": _cache[4] || (_cache[4] = $event => ((draft.value.https_listener) = $event)),
                  label: "提供私网 HTTPS 审批入口",
                  color: "primary",
                  density: "compact",
                  "hide-details": "",
                  inset: ""
                }, null, 8, ["modelValue"]),
                (draft.value.https_listener)
                  ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_4$1, [
                      _createVNode$1(_component_VTextField, {
                        modelValue: draft.value.https_host,
                        "onUpdate:modelValue": _cache[5] || (_cache[5] = $event => ((draft.value.https_host) = $event)),
                        label: "本机 Tailscale HTTPS 域名（链路自检）",
                        placeholder: "resourceflow-approval.example.ts.net",
                        hint: "用于从协调端回环检查 Serve、Relay 和插件 RPC",
                        "persistent-hint": "",
                        density: "comfortable",
                        "hide-details": "auto"
                      }, null, 8, ["modelValue"]),
                      _createVNode$1(_component_VTextField, {
                        modelValue: draft.value.https_proxy,
                        "onUpdate:modelValue": _cache[6] || (_cache[6] = $event => ((draft.value.https_proxy) = $event)),
                        label: "链路自检 SOCKS5 代理（可选）",
                        placeholder: "socks5h://tailscale-resourceflow:1055",
                        hint: "协调端容器无法直连 tailnet 时填写",
                        "persistent-hint": "",
                        density: "comfortable",
                        "hide-details": "auto"
                      }, null, 8, ["modelValue"])
                    ]))
                  : _createCommentVNode$1("", true),
                (draft.value.https_listener)
                  ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_5$1, [
                      _createElementVNode$1("div", _hoisted_6$1, [
                        _createVNode$1(_component_VTextField, {
                          "model-value": state.value.coordinator_authority_id || '',
                          label: "共享账本 ID",
                          class: "shared-settings__instance",
                          readonly: "",
                          density: "comfortable",
                          "hide-details": ""
                        }, null, 8, ["model-value"]),
                        _createVNode$1(_component_VTextField, {
                          modelValue: draft.value.https_token,
                          "onUpdate:modelValue": _cache[7] || (_cache[7] = $event => ((draft.value.https_token) = $event)),
                          type: "password",
                          autocomplete: "new-password",
                          label: state.value.https_token_configured ? '本机私网审批密钥（已保存）' : '本机私网审批密钥',
                          density: "comfortable",
                          "hide-details": ""
                        }, null, 8, ["modelValue", "label"])
                      ]),
                      _createVNode$1(_component_VTextarea, {
                        modelValue: draft.value.https_peers,
                        "onUpdate:modelValue": _cache[8] || (_cache[8] = $event => ((draft.value.https_peers) = $event)),
                        label: "允许的私网设备",
                        hint: "每行：实例 ID、账本所有者 ID、密钥指纹（空格分隔）",
                        rows: "4",
                        "max-rows": "4",
                        density: "comfortable"
                      }, null, 8, ["modelValue"])
                    ]))
                  : _createCommentVNode$1("", true),
                (draft.value.https_listener)
                  ? (_openBlock$1(), _createElementBlock$1("dl", _hoisted_7$1, [
                      _createElementVNode$1("div", null, [
                        _cache[19] || (_cache[19] = _createElementVNode$1("dt", null, "协调端：", -1)),
                        _createElementVNode$1("dd", null, _toDisplayString$1(state.value.host_coordinator ? state.value.coordinator_running ? '本机运行中' : '本机未运行' : '远端'), 1)
                      ]),
                      _createElementVNode$1("div", null, [
                        _cache[20] || (_cache[20] = _createElementVNode$1("dt", null, "最近审批确认：", -1)),
                        _createElementVNode$1("dd", null, _toDisplayString$1(timestamp(state.value.last_ok)), 1)
                      ]),
                      _createElementVNode$1("div", null, [
                        _cache[21] || (_cache[21] = _createElementVNode$1("dt", null, "协调端规则版本：", -1)),
                        _createElementVNode$1("dd", null, _toDisplayString$1(state.value.probe?.policy?.revision?.slice(0, 12) || '-'), 1)
                      ]),
                      _createElementVNode$1("div", null, [
                        _cache[22] || (_cache[22] = _createElementVNode$1("dt", null, "私网链路自检：", -1)),
                        _createElementVNode$1("dd", null, _toDisplayString$1(!state.value.approval_health?.configured ? '待配置自检域名' :
            state.value.approval_health.state === 'down' ? `异常：${state.value.approval_health.error || '等待恢复'}` :
              state.value.approval_health.state === 'up' ? '正常' : '等待首次检查'), 1)
                      ])
                    ]))
                  : _createCommentVNode$1("", true)
              ]))
            : (_openBlock$1(), _createElementBlock$1("div", _hoisted_8$1, [
                _createVNode$1(_component_VTextField, {
                  modelValue: draft.value.https_host,
                  "onUpdate:modelValue": _cache[9] || (_cache[9] = $event => ((draft.value.https_host) = $event)),
                  label: "协调端 Tailscale HTTPS 域名",
                  placeholder: "approval.example.ts.net",
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue"]),
                _createVNode$1(_component_VTextField, {
                  modelValue: draft.value.https_authority_id,
                  "onUpdate:modelValue": _cache[10] || (_cache[10] = $event => ((draft.value.https_authority_id) = $event)),
                  label: "协调端共享账本 ID",
                  class: "shared-settings__instance",
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue"])
              ])),
          (!draft.value.host_coordinator)
            ? (_openBlock$1(), _createBlock$1(_component_VTextField, {
                key: 3,
                modelValue: draft.value.https_proxy,
                "onUpdate:modelValue": _cache[11] || (_cache[11] = $event => ((draft.value.https_proxy) = $event)),
                label: "私网审批 SOCKS5 代理（可选）",
                placeholder: "socks5h://tailscale-resourceflow:1055",
                hint: "仅本机访问协调端时使用；留空则直连",
                "persistent-hint": "",
                density: "comfortable",
                "hide-details": "auto"
              }, null, 8, ["modelValue"]))
            : _createCommentVNode$1("", true),
          (!draft.value.host_coordinator || !draft.value.https_listener)
            ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_9$1, [
                _createElementVNode$1("div", _hoisted_10$1, [
                  _createVNode$1(_component_VTextField, {
                    modelValue: draft.value.https_token,
                    "onUpdate:modelValue": _cache[12] || (_cache[12] = $event => ((draft.value.https_token) = $event)),
                    type: "password",
                    autocomplete: "new-password",
                    label: state.value.https_token_configured ? '本机私网审批密钥（已保存）' : '本机私网审批密钥',
                    density: "comfortable",
                    "hide-details": ""
                  }, null, 8, ["modelValue", "label"])
                ]),
                _createElementVNode$1("dl", _hoisted_11$1, [
                  _createElementVNode$1("div", null, [
                    _cache[23] || (_cache[23] = _createElementVNode$1("dt", null, "协调端：", -1)),
                    _createElementVNode$1("dd", null, _toDisplayString$1(state.value.host_coordinator ? state.value.coordinator_running ? '本机运行中' : '本机未运行' : '远端'), 1)
                  ]),
                  _createElementVNode$1("div", null, [
                    _cache[24] || (_cache[24] = _createElementVNode$1("dt", null, "最近审批确认：", -1)),
                    _createElementVNode$1("dd", null, _toDisplayString$1(timestamp(state.value.last_ok)), 1)
                  ]),
                  _createElementVNode$1("div", null, [
                    _cache[25] || (_cache[25] = _createElementVNode$1("dt", null, "协调端规则版本：", -1)),
                    _createElementVNode$1("dd", null, _toDisplayString$1(state.value.probe?.policy?.revision?.slice(0, 12) || '-'), 1)
                  ])
                ])
              ]))
            : _createCommentVNode$1("", true)
        ], 64))
      : (_openBlock$1(), _createElementBlock$1(_Fragment$1, { key: 6 }, [
          (activeFilter.value)
            ? (_openBlock$1(), _createElementBlock$1("div", {
                key: 0,
                class: _normalizeClass$1(["shared-settings__search approval-search", { 'approval-search--requests': __props.recordTab === 'requests' }])
              }, [
                _createVNode$1(_component_VTextField, {
                  modelValue: activeFilter.value.query,
                  "onUpdate:modelValue": _cache[13] || (_cache[13] = $event => ((activeFilter.value.query) = $event)),
                  label: "搜索记录",
                  "prepend-inner-icon": "mdi-magnify",
                  clearable: "",
                  maxlength: "200",
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue"]),
                (__props.recordTab === 'records')
                  ? (_openBlock$1(), _createBlock$1(_component_VSelect, {
                      key: 0,
                      modelValue: activeFilter.value.owner,
                      "onUpdate:modelValue": _cache[14] || (_cache[14] = $event => ((activeFilter.value.owner) = $event)),
                      label: "下载方筛选",
                      items: ownerOptions.value,
                      "item-title": "title",
                      "item-value": "value",
                      clearable: "",
                      density: "comfortable",
                      "hide-details": ""
                    }, null, 8, ["modelValue", "items"]))
                  : _createCommentVNode$1("", true),
                _createVNode$1(_component_VSelect, {
                  modelValue: activeFilter.value.media_category,
                  "onUpdate:modelValue": _cache[15] || (_cache[15] = $event => ((activeFilter.value.media_category) = $event)),
                  label: "类别筛选",
                  items: categoryOptions.value,
                  "item-title": "title",
                  "item-value": "value",
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue", "items"]),
                _createVNode$1(_component_VSelect, {
                  modelValue: activeFilter.value.site_name,
                  "onUpdate:modelValue": _cache[16] || (_cache[16] = $event => ((activeFilter.value.site_name) = $event)),
                  label: "站点筛选",
                  items: siteOptions.value,
                  "item-title": "title",
                  "item-value": "value",
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue", "items"]),
                _createVNode$1(_component_VSelect, {
                  modelValue: activeFilter.value.status,
                  "onUpdate:modelValue": _cache[17] || (_cache[17] = $event => ((activeFilter.value.status) = $event)),
                  label: "状态筛选",
                  items: statusOptions.value,
                  density: "comfortable",
                  "hide-details": ""
                }, null, 8, ["modelValue", "items"])
              ], 2))
            : _createCommentVNode$1("", true),
          (__props.recordTab === 'requests')
            ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_12$1, [
                (!recordsLoading.value && !recordRows.value.items.length)
                  ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_13$1, _toDisplayString$1(activeFilter.value.query || activeFilter.value.owner || activeFilter.value.media_category || activeFilter.value.site_name || activeFilter.value.status ? '无匹配记录' : '暂无共享申请'), 1))
                  : _createCommentVNode$1("", true),
                (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(requestRows.value, (row) => {
                  return (_openBlock$1(), _createElementBlock$1("article", {
                    key: row.displayKey,
                    class: "shared-settings__record"
                  }, [
                    _createElementVNode$1("div", _hoisted_14$1, [
                      (row.mediaSummaries.length)
                        ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_15$1, [
                            (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(row.mediaSummaries, (summary, index) => {
                              return (_openBlock$1(), _createElementBlock$1("div", {
                                key: index,
                                class: "shared-settings__preview shared-settings__media-summary shared-settings__info text-body-2"
                              }, [
                                _createElementVNode$1("span", null, _toDisplayString$1(summary), 1)
                              ]))
                            }), 128))
                          ]))
                        : (_openBlock$1(), _createElementBlock$1("strong", _hoisted_16$1, _toDisplayString$1(row.title), 1)),
                      _createElementVNode$1("span", {
                        class: "shared-settings__badge",
                        "data-tone": phaseColors[row.phase] || 'secondary'
                      }, [
                        _createVNode$1(_component_VIcon, {
                          icon: phaseIcons[row.phase] || 'mdi-clock-outline',
                          size: "16"
                        }, null, 8, ["icon"]),
                        _createTextVNode$1(" " + _toDisplayString$1(requestSummary(row)), 1)
                      ], 8, _hoisted_17$1)
                    ]),
                    _createElementVNode$1("div", _hoisted_18$1, [
                      _createElementVNode$1("span", null, "申请时间：" + _toDisplayString$1(timestamp(row.created)), 1),
                      (row.download_started_at)
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_19$1, "下载开始：" + _toDisplayString$1(timestamp(row.download_started_at)), 1))
                        : _createCommentVNode$1("", true),
                      (row.slow_cancel_at)
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_20$1, "低速处理：" + _toDisplayString$1(timestamp(row.slow_cancel_at)), 1))
                        : _createCommentVNode$1("", true),
                      (row.timeout_at)
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_21$1, "超时处理：" + _toDisplayString$1(timestamp(row.timeout_at)), 1))
                        : _createCommentVNode$1("", true),
                      _createElementVNode$1("span", null, "站点：" + _toDisplayString$1(row.site_name || '-'), 1),
                      (_unref$1(requestMediaCategory)(row))
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_22$1, "媒体类别：" + _toDisplayString$1(_unref$1(requestMediaCategory)(row)), 1))
                        : _createCommentVNode$1("", true),
                      (_unref$1(requestPriorityLevels)(row))
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_23$1, "命中档位：" + _toDisplayString$1(_unref$1(requestPriorityLevels)(row)), 1))
                        : _createCommentVNode$1("", true)
                    ]),
                    (row.phase === 'released')
                      ? (_openBlock$1(), _createElementBlock$1("p", _hoisted_24$1, " 释放原因：" + _toDisplayString$1(row.release_reason || '旧版本记录未保存具体释放原因，无法追溯') + "。未完成文件占位已释放，已完成文件记录保留。 ", 1))
                      : _createCommentVNode$1("", true),
                    (row.error && !['rejected', 'released'].includes(row.phase))
                      ? (_openBlock$1(), _createElementBlock$1("p", {
                          key: 1,
                          class: _normalizeClass$1(row.timeout_reason || row.slow_cancel_reason ? 'shared-settings__cleanup-note text-body-2' : 'shared-settings__error text-body-2')
                        }, _toDisplayString$1(row.error), 3))
                      : _createCommentVNode$1("", true),
                    (row.phase === 'uncertain')
                      ? (_openBlock$1(), _createBlock$1(_component_VBtn, {
                          key: 2,
                          size: "small",
                          variant: "tonal",
                          color: "warning",
                          "prepend-icon": "mdi-check-circle-outline",
                          loading: releaseBusyId.value === row.request_id,
                          disabled: Boolean(releaseBusyId.value),
                          onClick: $event => (confirmRelease(row))
                        }, {
                          default: _withCtx$1(() => [...(_cache[26] || (_cache[26] = [
                            _createTextVNode$1(" 确认任务已移除并释放占位 ", -1)
                          ]))]),
                          _: 1
                        }, 8, ["loading", "disabled", "onClick"]))
                      : _createCommentVNode$1("", true),
                    (row.integrity_error)
                      ? (_openBlock$1(), _createElementBlock$1("p", _hoisted_25$1, _toDisplayString$1(row.integrity_error), 1))
                      : _createCommentVNode$1("", true),
                    (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(row.rejectionSummaries, (reason, index) => {
                      return (_openBlock$1(), _createElementBlock$1("p", {
                        key: index,
                        class: "shared-settings__reason text-body-2"
                      }, _toDisplayString$1(reason), 1))
                    }), 128)),
                    _createElementVNode$1("div", _hoisted_26$1, [
                      _createElementVNode$1("span", _hoisted_27$1, "申请编号：" + _toDisplayString$1(row.request_id), 1),
                      (row.claimSummary)
                        ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_28$1, " 关联占位：" + _toDisplayString$1(row.claimSummary), 1))
                        : _createCommentVNode$1("", true)
                    ])
                  ]))
                }), 128))
              ]))
            : (__props.recordTab === 'records' && (state.value.host_coordinator || state.value.enabled))
              ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_29$1, [
                  (!recordsLoading.value && !recordRows.value.items.length)
                    ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_30$1, _toDisplayString$1(activeFilter.value.query || activeFilter.value.owner || activeFilter.value.media_category || activeFilter.value.site_name || activeFilter.value.status ? '无匹配记录' : '暂无共享占位'), 1))
                    : _createCommentVNode$1("", true),
                  (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(sharedRecordRows.value, (row) => {
                    return (_openBlock$1(), _createElementBlock$1("article", {
                      key: row.displayKey,
                      class: "shared-settings__record"
                    }, [
                      _createElementVNode$1("div", _hoisted_31$1, [
                        _createElementVNode$1("div", _hoisted_32$1, [
                          (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(row.mediaSummaries, (summary, index) => {
                            return (_openBlock$1(), _createElementBlock$1("div", {
                              key: index,
                              class: "shared-settings__preview shared-settings__media-summary shared-settings__info text-body-2"
                            }, [
                              _createElementVNode$1("span", null, _toDisplayString$1(summary), 1)
                            ]))
                          }), 128))
                        ]),
                        _createElementVNode$1("span", {
                          class: "shared-settings__badge",
                          "data-tone": phaseColors[row.state] || 'secondary'
                        }, [
                          _createVNode$1(_component_VIcon, {
                            icon: phaseIcons[row.state] || 'mdi-clock-outline',
                            size: "16"
                          }, null, 8, ["icon"]),
                          _createTextVNode$1(" " + _toDisplayString$1(sharedRecordStateLabel(row)), 1)
                        ], 8, _hoisted_33$1)
                      ]),
                      _createElementVNode$1("strong", _hoisted_34$1, _toDisplayString$1(row.title), 1),
                      _createElementVNode$1("div", _hoisted_35$1, [
                        _createElementVNode$1("span", null, "申请时间：" + _toDisplayString$1(timestamp(row.created)), 1),
                        (row.download_started_at)
                          ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_36$1, "下载开始：" + _toDisplayString$1(timestamp(row.download_started_at)), 1))
                          : _createCommentVNode$1("", true),
                        _createElementVNode$1("span", null, "站点：" + _toDisplayString$1(row.site_name || '-'), 1),
                        (_unref$1(requestMediaCategory)(row))
                          ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_37$1, "媒体类别：" + _toDisplayString$1(_unref$1(requestMediaCategory)(row)), 1))
                          : _createCommentVNode$1("", true),
                        (_unref$1(requestPriorityLevels)(row))
                          ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_38$1, "命中档位：" + _toDisplayString$1(_unref$1(requestPriorityLevels)(row)), 1))
                          : _createCommentVNode$1("", true),
                        _createElementVNode$1("span", _hoisted_39$1, "下载方：" + _toDisplayString$1(sharedRecordOwner(row)), 1)
                      ]),
                      _createElementVNode$1("div", _hoisted_40$1, [
                        _createElementVNode$1("span", _hoisted_41$1, "占位编号：" + _toDisplayString$1(sharedRecordIds(row)), 1),
                        (row.request_id)
                          ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_42$1, "关联申请：" + _toDisplayString$1(row.request_id), 1))
                          : _createCommentVNode$1("", true)
                      ])
                    ]))
                  }), 128))
                ]))
              : _createCommentVNode$1("", true),
          (activeFilter.value)
            ? (_openBlock$1(), _createBlock$1(SharedRecordPagination, {
                key: 3,
                modelValue: recordPage.value,
                "onUpdate:modelValue": [
                  _cache[18] || (_cache[18] = $event => ((recordPage).value = $event)),
                  loadRecords
                ],
                total: recordRows.value.total
              }, null, 8, ["modelValue", "total"]))
            : _createCommentVNode$1("", true)
        ], 64))
  ], 2))
}
}

};
const SharedSettingsPanel = /*#__PURE__*/_export_sfc(_sfc_main$1, [['__scopeId',"data-v-6c1e50e7"]]);

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,withCtx:_withCtx,openBlock:_openBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,mergeProps:_mergeProps,createElementBlock:_createElementBlock,unref:_unref,renderList:_renderList,Fragment:_Fragment,normalizeClass:_normalizeClass,normalizeStyle:_normalizeStyle} = await importShared('vue');


const _hoisted_1 = { class: "resourceflow-page__header" };
const _hoisted_2 = { class: "resourceflow-page__identity" };
const _hoisted_3 = { class: "resourceflow-page__actions" };
const _hoisted_4 = {
  key: 2,
  class: "resourceflow-loading"
};
const _hoisted_5 = {
  key: 3,
  class: "resourceflow-empty"
};
const _hoisted_6 = { class: "resourceflow-layout" };
const _hoisted_7 = { class: "resourceflow-task-rail__head" };
const _hoisted_8 = { class: "resourceflow-task-list" };
const _hoisted_9 = ["aria-pressed", "onClick"];
const _hoisted_10 = { class: "resourceflow-task-item__title" };
const _hoisted_11 = { class: "resourceflow-task-item__meta" };
const _hoisted_12 = {
  key: 0,
  class: "resourceflow-workspace"
};
const _hoisted_13 = { class: "resourceflow-task-head" };
const _hoisted_14 = { class: "resourceflow-task-head__identity" };
const _hoisted_15 = { class: "resourceflow-task-head__title" };
const _hoisted_16 = { class: "resourceflow-task-head__actions" };
const _hoisted_17 = { class: "resourceflow-stat-grid" };
const _hoisted_18 = { key: 0 };
const _hoisted_19 = { key: 1 };
const _hoisted_20 = { class: "resourceflow-overview-grid" };
const _hoisted_21 = { class: "resourceflow-panel__head" };
const _hoisted_22 = { class: "resourceflow-facts" };
const _hoisted_23 = { key: 0 };
const _hoisted_24 = { class: "resourceflow-panel__head" };
const _hoisted_25 = { class: "text-body-2 text-medium-emphasis" };
const _hoisted_26 = { class: "resourceflow-run-summary" };
const _hoisted_27 = { class: "resourceflow-panel__head" };
const _hoisted_28 = { class: "resourceflow-panel__title-row" };
const _hoisted_29 = { class: "torrent-title-cell" };
const _hoisted_30 = { class: "resourceflow-mobile-torrents" };
const _hoisted_31 = { class: "resourceflow-mobile-torrent__head" };
const _hoisted_32 = { class: "resourceflow-mobile-torrent__meta" };
const _hoisted_33 = { class: "text-body-2 text-medium-emphasis" };
const _hoisted_34 = {
  key: 0,
  class: "resourceflow-table-empty"
};
const _hoisted_35 = { class: "resourceflow-diagnostic-head" };
const _hoisted_36 = { class: "text-subtitle-1 font-weight-medium" };
const _hoisted_37 = { class: "text-body-2 text-medium-emphasis" };
const _hoisted_38 = { class: "resourceflow-diagnostic-grid" };
const _hoisted_39 = { class: "resourceflow-pipeline" };
const _hoisted_40 = { class: "resourceflow-pipeline__index" };
const _hoisted_41 = {
  key: 0,
  class: "resourceflow-reasons"
};
const _hoisted_42 = { class: "resourceflow-reason__track" };
const _hoisted_43 = {
  key: 1,
  class: "resourceflow-table-empty"
};
const _hoisted_44 = { class: "resourceflow-events" };
const _hoisted_45 = {
  key: 0,
  class: "text-error"
};
const _hoisted_46 = {
  key: 0,
  class: "resourceflow-table-empty"
};
const _hoisted_47 = { class: "resourceflow-config-grid" };
const _hoisted_48 = { class: "resourceflow-facts resourceflow-facts--two" };
const _hoisted_49 = { class: "resourceflow-config-actions" };
const _hoisted_50 = { class: "global-settings__progress" };
const _hoisted_51 = { class: "global-settings__section" };
const _hoisted_52 = { class: "global-settings__toggles" };
const _hoisted_53 = { class: "global-settings__section" };
const _hoisted_54 = { class: "global-settings__grid global-settings__delete-policy" };
const _hoisted_55 = { class: "global-settings__grid global-settings__limits" };
const _hoisted_56 = { class: "global-settings__section" };
const _hoisted_57 = { class: "global-settings__grid global-settings__recent-date" };
const _hoisted_58 = { class: "global-settings__recent-ai" };
const _hoisted_59 = {
  key: 0,
  class: "global-settings__grid global-settings__recent-ai-config"
};
const _hoisted_60 = { class: "global-settings__section" };
const _hoisted_61 = { class: "global-settings__grid global-settings__selection" };
const _hoisted_62 = {
  key: 1,
  class: "global-settings__priority-modes"
};
const _hoisted_63 = { class: "global-settings__section" };
const _hoisted_64 = { class: "global-settings__section" };
const _hoisted_65 = { class: "global-settings__grid global-settings__aliases" };
const _hoisted_66 = { class: "global-settings__footer" };
const _hoisted_67 = { class: "global-settings__footer-group" };
const _hoisted_68 = ["data-tone"];
const _hoisted_69 = { class: "global-settings__footer-group" };
const _hoisted_70 = { class: "channel-dedup__tab-content" };

const {computed,inject,onMounted,onUnmounted,ref,watch} = await importShared('vue');


const _sfc_main = {
  __name: 'ResourceFlowWorkbench',
  props: {
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: 'ResourceFlow' },
  initialTab: { type: String, default: 'overview' },
  showClose: { type: Boolean, default: false },
  compact: { type: Boolean, default: false },
},
  emits: ['close', 'action'],
  setup(__props, { expose: __expose, emit: __emit }) {

const props = __props;

const emit = __emit;
const loading = ref(true);
const taskLoading = ref(false);
const saving = ref(false);
const error = ref('');
// 首次状态请求完成前，不把默认的停用状态展示给用户。
const statusLoaded = ref(false);
const status = ref({
  enabled: false,
  show_sidebar_nav: true,
  summary: {},
  tasks: [],
  options: { sites: [], downloaders: [] },
});
const taskDetail = ref(null);
const selectedTaskId = ref('');
const activeTab = ref(props.initialTab);
const torrentState = ref('active');
const torrentPage = ref(1);
const editorOpen = ref(false);
const editorTask = ref(cloneTask());
const deleteDialog = ref(false);
const clearDialog = ref(false);
const settingsDialog = ref(false);
const settingsError = ref('');
const settingsTestFeedback = ref(null);
const settingsReady = ref(false);
const channelDedupDialog = ref(false);
const channelDedupLoading = ref(false);
const channelDedupError = ref('');
const sharedSettingsPanel = ref(null);
const sharedRecordsPanel = ref(null);
const sharedHost = ref(false);
const sharedRole = ref({ enabled: false, host_coordinator: false });
const sharedRecordsHost = ref(false);
const sharedRecordsLoading = ref(false);
const approvalTab = ref('requests');
const approvalLoading = computed(() => (
  channelDedupLoading.value || sharedRecordsLoading.value
));
const channelDedup = ref({ enabled: false, channels: [], attributes: [], records: [] });
const channelDedupDraft = ref({
  enabled: false, channels: '', attributes: [], size_tolerance_pct: 5,
  unknown_policy: 'exclude', identity_aliases: '', cancel_downloading: false,
  movie_identity_aliases: '', priority_groups: [], priority_modes: {},
});
const doubanOnlyActions = [
  { value: 'exclude', title: '排除过滤' },
  { value: 'download', title: '执行下载' },
];
const priorityGroupOptions = computed(() => status.value.options?.priority_rule_groups || []);
const settingsDraft = ref({
  enabled: false,
  show_sidebar_nav: true,
  global_disksize: null,
  global_maxdlcount: null,
  global_maxupspeed: null,
  global_maxdlspeed: null,
  global_proxy_delete: false,
  global_torrent_blacklist_enabled: false,
  hide_priority_filter_records: false,
  global_delete_size_range: null,
  shared_slow_download_minutes: 15,
  shared_min_download_kib_s: 100,
  recent_missing_date_tolerance_days: 7,
  recent_air_timezone_grace_days: 2,
  recent_missing_date_ai_enabled: false,
  recent_ai_api_base_url: '',
  recent_ai_model: '',
  recent_ai_api_key: '',
  recent_ai_api_key_set: false,
  recent_ai_api_key_clear: false,
  douban_only_action: 'exclude',
});
const hostToast = inject('moviepilot:toast', null);
let refreshTimer;

const pluginBase = computed(() => `plugin/${props.pluginId || 'ResourceFlow'}`);
const tasks = computed(() => status.value.tasks || []);
const selectedTask = computed(() => tasks.value.find(item => item.id === selectedTaskId.value) || null);
const selectedState = computed(() => taskStateMeta(selectedTask.value?.state));
const taskConfig = computed(() => taskDetail.value?.task || {});
const taskRuns = computed(() => taskDetail.value?.runs || []);
const latestBrushRun = computed(() => taskRuns.value.find(item => item.kind === 'brush') || null);
const torrentData = computed(() => taskDetail.value?.torrents || { items: [], total: 0, page: 1, page_size: 50 });
const totalTorrentPages = computed(() => Math.max(Math.ceil(torrentData.value.total / torrentData.value.page_size), 1));
const seedingPercent = computed(() => {
  const limit = Number(taskConfig.value.disksize || 0) * 1024 ** 3;
  if (!limit) return 0
  return Math.min(Math.round((Number(selectedTask.value?.seeding_size || 0) * 100) / limit), 100)
});
const reasonEntries = computed(() => {
  const reasons = latestBrushRun.value?.reason_counts || {};
  return Object.entries(reasons)
    .map(([label, count]) => ({ label, count: Number(count || 0) }))
    .sort((left, right) => right.count - left.count)
});
const maxReasonCount = computed(() => Math.max(1, ...reasonEntries.value.map(item => item.count)));
const pipelineStages = computed(() => {
  const run = latestBrushRun.value || {};
  const sourceCount = Number(run.source_count || 0);
  const candidateCount = Number(run.candidate_count || 0);
  const addedCount = Number(run.added_count || 0);
  return [
    { title: '获取站点种子', detail: taskConfig.value.rss_support ? 'RSS' : '站点列表页', count: sourceCount },
    { title: '排除订阅内容', detail: `排除 ${Number(run.subscription_excluded || 0)} 个`, count: candidateCount },
    { title: '选种条件过滤', detail: `过滤 ${Number(run.filtered_count || 0)} 个`, count: addedCount },
    { title: '添加下载任务', detail: run.success === false ? '执行失败' : '下载器已确认', count: addedCount },
  ]
});

const torrentHeaders = [
  { title: '种子', key: 'title', sortable: false },
  { title: '状态', key: 'status', sortable: false },
  { title: '大小', key: 'size', align: 'end', sortable: false },
  { title: '上传', key: 'uploaded', align: 'end', sortable: false },
  { title: '分享率', key: 'ratio', align: 'end', sortable: false },
  { title: '处理条件', key: 'policy', sortable: false },
];

// 通过宿主注入的 Toast 显示操作结果，不在插件内创建第二套通知层。
function notify(text, color = 'success') {
  const method = ['error', 'info', 'warning', 'success'].includes(color) ? color : 'success';
  if (typeof hostToast?.[method] === 'function') {
    hostToast[method](text);
  } else if (method === 'error') {
    error.value = text;
  }
}

// 从插件状态接口加载全局设置和任务摘要。
async function loadStatus({ preserveSelection = true, loadDetail = true, resetDraft = false } = {}) {
  loading.value = true;
  error.value = '';
  try {
    const data = unwrapResponse(await props.api.get(`${pluginBase.value}/status`));
    status.value = data || status.value;
    statusLoaded.value = true;
    if (!settingsDialog.value || resetDraft) settingsDraft.value = {
      enabled: Boolean(status.value.enabled),
      show_sidebar_nav: status.value.show_sidebar_nav !== false,
      global_disksize: status.value.global_disksize ?? null,
      global_maxdlcount: status.value.global_maxdlcount ?? null,
      global_maxupspeed: status.value.global_maxupspeed ?? null,
      global_maxdlspeed: status.value.global_maxdlspeed ?? null,
      global_proxy_delete: Boolean(status.value.global_proxy_delete),
      global_torrent_blacklist_enabled: Boolean(status.value.global_torrent_blacklist_enabled),
      hide_priority_filter_records: Boolean(status.value.hide_priority_filter_records),
      global_delete_size_range: status.value.global_delete_size_range ?? null,
      shared_slow_download_minutes: Number(status.value.shared_slow_download_minutes ?? 15),
      shared_min_download_kib_s: Number(status.value.shared_min_download_kib_s ?? 100),
      recent_missing_date_tolerance_days: Number(status.value.recent_missing_date_tolerance_days || 7),
      recent_air_timezone_grace_days: Number(status.value.recent_air_timezone_grace_days ?? 2),
      recent_missing_date_ai_enabled: Boolean(status.value.recent_missing_date_ai_enabled),
      recent_ai_api_base_url: status.value.recent_ai_api_base_url || '',
      recent_ai_model: status.value.recent_ai_model || '',
      recent_ai_api_key: '',
      recent_ai_api_key_set: Boolean(status.value.recent_ai_api_key_set),
      recent_ai_api_key_clear: false,
      douban_only_action: status.value.douban_only_action === 'download' ? 'download' : 'exclude',
    };
    const selectedStillExists = tasks.value.some(item => item.id === selectedTaskId.value);
    if (!preserveSelection || !selectedStillExists) selectedTaskId.value = tasks.value[0]?.id || '';
    if (loadDetail && selectedTaskId.value) await loadTaskDetail();
  } catch (err) {
    error.value = err?.message || '加载刷流任务失败';
  } finally {
    loading.value = false;
  }
}

// 加载选中任务的配置、诊断记录和当前分页种子。
async function loadTaskDetail() {
  if (!selectedTaskId.value) {
    taskDetail.value = null;
    return
  }
  taskLoading.value = true;
  try {
    const query = `state=${torrentState.value}&page=${torrentPage.value}&page_size=50`;
    taskDetail.value = unwrapResponse(
      await props.api.get(`${pluginBase.value}/tasks/${selectedTaskId.value}?${query}`),
    );
  } catch (err) {
    error.value = err?.message || '加载任务详情失败';
  } finally {
    taskLoading.value = false;
  }
}

// 切换左侧任务并从第一页加载对应明细。
async function selectTask(taskId) {
  if (!taskId || taskId === selectedTaskId.value) return
  selectedTaskId.value = taskId;
  torrentState.value = 'active';
  torrentPage.value = 1;
  await loadTaskDetail();
}

// 同时刷新任务摘要和当前任务详情。
async function refreshAll(showMessage = false) {
  await loadStatus();
  if (showMessage) notify('刷流任务数据已刷新');
  emit('action');
}

// 打开一个空白任务草稿。
function openCreateTask() {
  editorTask.value = cloneTask();
  editorOpen.value = true;
}

// 打开当前任务的服务端配置快照。
function openEditTask() {
  if (!taskConfig.value.id) return
  editorTask.value = cloneTask(taskConfig.value);
  editorOpen.value = true;
}

// 通过任务 API 创建或更新任务并刷新调度状态。
async function saveTask(task) {
  saving.value = true;
  try {
    const response = task.id
      ? await props.api.put(`${pluginBase.value}/tasks/${task.id}`, task)
      : await props.api.post(`${pluginBase.value}/tasks`, task);
    const detail = unwrapResponse(response);
    editorOpen.value = false;
    selectedTaskId.value = detail?.task?.id || task.id || selectedTaskId.value;
    await loadStatus();
    notify(task.id ? '刷流任务已更新' : '刷流任务已创建');
  } catch (err) {
    notify(err?.message || '保存刷流任务失败', 'error');
  } finally {
    saving.value = false;
  }
}

// 切换当前任务启停状态并立即重建宿主调度。
async function toggleSelectedTask() {
  if (!selectedTask.value) return
  saving.value = true;
  try {
    unwrapResponse(
      await props.api.post(`${pluginBase.value}/tasks/${selectedTaskId.value}/state`, {
        enabled: !selectedTask.value.enabled,
      }),
    );
    await loadStatus();
    notify(selectedTask.value?.enabled ? '刷流任务已启用' : '刷流任务已暂停');
  } catch (err) {
    notify(err?.message || '更新任务状态失败', 'error');
  } finally {
    saving.value = false;
  }
}

// 提交一次刷流刷新或种子检查操作。
async function runOperation(operation) {
  if (!selectedTaskId.value) return
  saving.value = true;
  try {
    const path = operation === 'brush' ? 'run' : 'check';
    unwrapResponse(await props.api.post(`${pluginBase.value}/tasks/${selectedTaskId.value}/${path}`, {}));
    await loadStatus();
    notify(operation === 'brush' ? '刷流刷新已提交' : '种子检查已提交');
  } catch (err) {
    notify(err?.message || '提交任务失败', 'error');
  } finally {
    saving.value = false;
  }
}

async function openSettings() {
  settingsError.value = '';
  settingsTestFeedback.value = null;
  settingsReady.value = false;
  settingsDialog.value = true;
  await loadStatus({ loadDetail: false, resetDraft: true });
  const loaded = await loadChannelDedup();
  settingsReady.value = loaded && !error.value;
}

// 依次保存共享连接、协调端规则及原全局设置；失败时保留弹窗。
async function saveSettings() {
  saving.value = true;
  settingsError.value = '';
  try {
    if (!settingsReady.value || !sharedSettingsPanel.value) throw new Error('全局设置尚未加载，请关闭后重试')
    const payload = normalizeSettings(settingsDraft.value);
    const shared = await sharedSettingsPanel.value.save();
    await saveChannelDedup(shared);
    status.value = unwrapResponse(await props.api.post(`${pluginBase.value}/settings`, payload));
    await loadStatus({ resetDraft: true });
    notify('全局设置已保存');
  } catch (err) {
    settingsError.value = `全局设置未全部保存：${err?.message || '保存失败'}`;
  } finally {
    saving.value = false;
  }
}

async function loadChannelDedup({ resetDraft = true } = {}) {
  channelDedupLoading.value = true;
  channelDedupError.value = '';
  try {
    const data = unwrapResponse(await props.api.get(`${pluginBase.value}/channel-dedup`));
    channelDedup.value = data || channelDedup.value;
    if (resetDraft) {
      channelDedupDraft.value = {
        enabled: Boolean(data?.enabled),
        cancel_downloading: Boolean(data?.cancel_downloading),
        channels: (data?.channels || []).join('\n'),
        attributes: [...(data?.attributes || [])],
        size_tolerance_pct: Number(data?.size_tolerance_pct ?? 5),
        unknown_policy: data?.unknown_policy || 'exclude',
        identity_aliases: Object.entries(data?.identity_aliases || {}).map(([name, id]) => `${name} = ${id}`).join('\n'),
        movie_identity_aliases: Object.entries(data?.movie_identity_aliases || {}).map(([name, id]) => `${name} = ${id}`).join('\n'),
        priority_groups: [...new Set(Object.values(data?.priority_groups || {}))],
        priority_modes: { ...(data?.priority_modes || {}) },
      };
    }
    return true
  } catch (err) {
    channelDedupError.value = err?.message || '读取资源去重设置失败';
    return false
  } finally {
    channelDedupLoading.value = false;
  }
}

async function openChannelDedup() {
  approvalTab.value = 'requests';
  sharedRecordsHost.value = false;
  channelDedupDialog.value = true;
  await loadChannelDedup();
}

async function refreshApprovalRecords() {
  await Promise.all([
    sharedRecordsPanel.value?.refresh(),
    loadChannelDedup({ resetDraft: false }),
  ]);
}

async function saveChannelDedup(shared) {
  const data = unwrapResponse(await props.api.post(`${pluginBase.value}/channel-dedup/settings`, {
    enabled: false,
    cancel_downloading: false,
    ...(shared.host_coordinator ? {
      attributes: [],
      priority_groups: Object.fromEntries(
        channelDedupDraft.value.priority_groups.map(name => [name, name]),
      ),
      priority_modes: Object.fromEntries(
        channelDedupDraft.value.priority_groups.map(name => [
          name, channelDedupDraft.value.priority_modes[name] || 'strict_upgrade',
        ]),
      ),
      size_tolerance_pct: channelDedupDraft.value.size_tolerance_pct,
      unknown_policy: channelDedupDraft.value.unknown_policy,
    } : {}),
    channels: '',
    ...((shared.host_coordinator || !shared.enabled) ? {
      identity_aliases: channelDedupDraft.value.identity_aliases,
      movie_identity_aliases: channelDedupDraft.value.movie_identity_aliases,
    } : {}),
  }));
  channelDedup.value = data || channelDedup.value;
}

// 删除当前没有活跃种子的任务。
async function confirmDeleteTask() {
  saving.value = true;
  try {
    unwrapResponse(await props.api.delete(`${pluginBase.value}/tasks/${selectedTaskId.value}`));
    deleteDialog.value = false;
    selectedTaskId.value = '';
    await loadStatus({ preserveSelection: false });
    notify('刷流任务已删除');
  } catch (err) {
    notify(err?.message || '删除刷流任务失败', 'error');
  } finally {
    saving.value = false;
  }
}

// 清空当前任务的统计、诊断与种子记录。
async function confirmClearTask() {
  saving.value = true;
  try {
    taskDetail.value = unwrapResponse(
      await props.api.post(`${pluginBase.value}/tasks/${selectedTaskId.value}/clear`, {}),
    );
    clearDialog.value = false;
    await loadStatus();
    notify('任务数据已清除');
  } catch (err) {
    notify(err?.message || '清除任务数据失败', 'error');
  } finally {
    saving.value = false;
  }
}

// 切换活跃或已删除种子分页视图。
async function changeTorrentState(value) {
  torrentState.value = value;
  torrentPage.value = 1;
  await loadTaskDetail();
}

// 加载指定页的种子记录。
async function changeTorrentPage(value) {
  torrentPage.value = value;
  await loadTaskDetail();
}

// 根据配置生成当前种子的下一项处理条件摘要。
function torrentPolicy(item) {
  if (item.deleted) return '已删除'
  if (item.hit_and_run && taskConfig.value.hr_seed_time) return `H&R ${taskConfig.value.hr_seed_time} 小时`
  if (taskConfig.value.seed_time) return `${taskConfig.value.seed_time} 小时后检查`
  if (taskConfig.value.seed_ratio) return `分享率 ${taskConfig.value.seed_ratio}`
  return taskConfig.value.proxy_delete ? '动态删种托管' : '等待删除条件'
}

// 返回种子当前下载或做种状态文本。
function torrentStateText(item) {
  const progress = torrentProgress(item);
  if (item.deleted) return '已删除'
  return progress >= 100 ? '做种' : `下载 ${progress}%`
}

// 将站点分享率状态格式化为当前值、无限或暂无数据。
function formatSiteRatio(siteRatio) {
  if (!siteRatio?.available) return '-'
  if (siteRatio.unlimited) return '∞'
  return Number(siteRatio.current || 0).toFixed(2)
}

watch(
  () => props.initialTab,
  value => {
    if (value) activeTab.value = value;
  },
);

onMounted(async () => {
  await loadStatus({ preserveSelection: false });
  refreshTimer = window.setInterval(() => {
    if (!editorOpen.value && !settingsDialog.value && document.visibilityState === 'visible') loadStatus();
    if (channelDedupDialog.value && document.visibilityState === 'visible') refreshApprovalRecords();
  }, 30000);
});

onUnmounted(() => {
  if (refreshTimer) window.clearInterval(refreshTimer);
});

__expose({ loadStatus, refreshAll, loading, saving });

return (_ctx, _cache) => {
  const _component_VIcon = _resolveComponent("VIcon");
  const _component_VChip = _resolveComponent("VChip");
  const _component_VBtn = _resolveComponent("VBtn");
  const _component_VTooltip = _resolveComponent("VTooltip");
  const _component_VAlert = _resolveComponent("VAlert");
  const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
  const _component_VListItem = _resolveComponent("VListItem");
  const _component_VSelect = _resolveComponent("VSelect");
  const _component_VSheet = _resolveComponent("VSheet");
  const _component_VAvatar = _resolveComponent("VAvatar");
  const _component_VTab = _resolveComponent("VTab");
  const _component_VTabs = _resolveComponent("VTabs");
  const _component_VDivider = _resolveComponent("VDivider");
  const _component_VProgressLinear = _resolveComponent("VProgressLinear");
  const _component_VBtnToggle = _resolveComponent("VBtnToggle");
  const _component_VDataTable = _resolveComponent("VDataTable");
  const _component_VPagination = _resolveComponent("VPagination");
  const _component_VWindowItem = _resolveComponent("VWindowItem");
  const _component_VWindow = _resolveComponent("VWindow");
  const _component_VCardTitle = _resolveComponent("VCardTitle");
  const _component_VSwitch = _resolveComponent("VSwitch");
  const _component_VTextField = _resolveComponent("VTextField");
  const _component_VCheckbox = _resolveComponent("VCheckbox");
  const _component_VTextarea = _resolveComponent("VTextarea");
  const _component_VCardText = _resolveComponent("VCardText");
  const _component_VCard = _resolveComponent("VCard");
  const _component_VDialog = _resolveComponent("VDialog");
  const _component_VSpacer = _resolveComponent("VSpacer");
  const _component_VProgressCircular = _resolveComponent("VProgressCircular");
  const _component_VCardActions = _resolveComponent("VCardActions");

  return (_openBlock(), _createElementBlock("div", {
    class: _normalizeClass(["resourceflow-page", { 'resourceflow-page--compact': __props.compact }])
  }, [
    _createElementVNode("header", _hoisted_1, [
      _createElementVNode("div", _hoisted_2, [
        _createVNode(_component_VIcon, {
          icon: "mdi-sync",
          color: "primary",
          size: "28"
        }),
        _cache[50] || (_cache[50] = _createElementVNode("div", null, [
          _createElementVNode("h1", null, "资源刷流"),
          _createElementVNode("p", null, "多站点任务独立调度与托管")
        ], -1))
      ]),
      _createElementVNode("div", _hoisted_3, [
        (status.value.summary.task_count)
          ? (_openBlock(), _createBlock(_component_VChip, {
              key: 0,
              size: "small",
              variant: "tonal"
            }, {
              default: _withCtx(() => [
                _createTextVNode(_toDisplayString(status.value.summary.running_count ?? status.value.summary.enabled_count ?? 0) + " / " + _toDisplayString(status.value.summary.task_count) + " 运行 ", 1)
              ]),
              _: 1
            }))
          : _createCommentVNode("", true),
        _createVNode(_component_VTooltip, { text: "共享下载审批" }, {
          activator: _withCtx(({ props: tooltipProps }) => [
            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
              icon: "mdi-send",
              variant: "text",
              "aria-label": "共享下载审批",
              onClick: openChannelDedup
            }), null, 16)
          ]),
          _: 1
        }),
        _createVNode(_component_VTooltip, { text: "全局设置" }, {
          activator: _withCtx(({ props: tooltipProps }) => [
            _createVNode(_component_VBtn, _mergeProps(tooltipProps, {
              icon: "mdi-tune-variant",
              variant: "text",
              "aria-label": "全局设置",
              onClick: openSettings
            }), null, 16)
          ]),
          _: 1
        }),
        (__props.showClose)
          ? (_openBlock(), _createBlock(_component_VBtn, {
              key: 1,
              icon: "mdi-close",
              variant: "text",
              "aria-label": "关闭",
              onClick: _cache[0] || (_cache[0] = $event => (emit('close')))
            }))
          : _createCommentVNode("", true)
      ])
    ]),
    (error.value)
      ? (_openBlock(), _createBlock(_component_VAlert, {
          key: 0,
          type: "error",
          variant: "tonal",
          closable: "",
          "onClick:close": _cache[1] || (_cache[1] = $event => (error.value = ''))
        }, {
          default: _withCtx(() => [
            _createTextVNode(_toDisplayString(error.value), 1)
          ]),
          _: 1
        }))
      : _createCommentVNode("", true),
    (statusLoaded.value && !status.value.enabled)
      ? (_openBlock(), _createBlock(_component_VAlert, {
          key: 1,
          type: "warning",
          variant: "tonal"
        }, {
          default: _withCtx(() => [...(_cache[51] || (_cache[51] = [
            _createTextVNode(" 插件当前未启用，任务配置与历史仍可查看，启用后才会注册刷新和检查服务。 ", -1)
          ]))]),
          _: 1
        }))
      : _createCommentVNode("", true),
    (loading.value && !tasks.value.length)
      ? (_openBlock(), _createElementBlock("div", _hoisted_4, [
          _createVNode(_component_VSkeletonLoader, { type: "list-item-three-line, list-item-three-line, article" })
        ]))
      : (!tasks.value.length)
        ? (_openBlock(), _createElementBlock("div", _hoisted_5, [
            _createVNode(_component_VIcon, {
              icon: "mdi-sync-off",
              size: "52",
              color: "medium-emphasis"
            }),
            _cache[53] || (_cache[53] = _createElementVNode("div", { class: "text-h6" }, "还没有刷流任务", -1)),
            _cache[54] || (_cache[54] = _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "创建任务后可为每个站点分别设置刷新、筛选和删种规则", -1)),
            _createVNode(_component_VBtn, {
              color: "primary",
              variant: "flat",
              "prepend-icon": "mdi-plus",
              onClick: openCreateTask
            }, {
              default: _withCtx(() => [...(_cache[52] || (_cache[52] = [
                _createTextVNode("创建第一个任务", -1)
              ]))]),
              _: 1
            })
          ]))
        : (_openBlock(), _createElementBlock(_Fragment, { key: 4 }, [
            _createVNode(_component_VSelect, {
              class: "resourceflow-mobile-select",
              "model-value": selectedTaskId.value,
              items: tasks.value,
              "item-title": "name",
              "item-value": "id",
              label: "当前任务",
              "hide-details": "",
              "onUpdate:modelValue": selectTask
            }, {
              item: _withCtx(({ props: itemProps, item }) => [
                _createVNode(_component_VListItem, _mergeProps(itemProps, {
                  subtitle: item.raw.site_name
                }), {
                  prepend: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: _unref(taskStateMeta)(item.raw.state).icon,
                      color: _unref(taskStateMeta)(item.raw.state).color
                    }, null, 8, ["icon", "color"])
                  ]),
                  _: 2
                }, 1040, ["subtitle"])
              ]),
              _: 1
            }, 8, ["model-value", "items"]),
            _createElementVNode("div", _hoisted_6, [
              _createVNode(_component_VSheet, {
                tag: "aside",
                class: "resourceflow-task-rail app-surface-static"
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_7, [
                    _cache[55] || (_cache[55] = _createElementVNode("span", { class: "text-subtitle-2" }, "刷流任务", -1)),
                    _createVNode(_component_VChip, {
                      size: "x-small",
                      variant: "tonal"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(tasks.value.length), 1)
                      ]),
                      _: 1
                    })
                  ]),
                  _createElementVNode("div", _hoisted_8, [
                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(tasks.value, (task) => {
                      return (_openBlock(), _createElementBlock("button", {
                        key: task.id,
                        type: "button",
                        class: _normalizeClass(["resourceflow-task-item", { 'resourceflow-task-item--selected': task.id === selectedTaskId.value }]),
                        "aria-pressed": task.id === selectedTaskId.value,
                        onClick: $event => (selectTask(task.id))
                      }, [
                        _createElementVNode("span", _hoisted_10, [
                          _createElementVNode("strong", null, _toDisplayString(task.name), 1),
                          _createElementVNode("span", {
                            class: _normalizeClass(["resourceflow-status-dot", `resourceflow-status-dot--${_unref(taskStateMeta)(task.state).color}`])
                          }, null, 2)
                        ]),
                        _createElementVNode("span", null, _toDisplayString(task.spec_dedup_enabled ? '下载审批 · ' : '') + _toDisplayString(task.site_name) + " · " + _toDisplayString(task.downloader), 1),
                        _createElementVNode("span", _hoisted_11, [
                          _createElementVNode("span", null, _toDisplayString(task.statistic.active || 0) + " 个种子", 1),
                          _createElementVNode("span", null, _toDisplayString(task.next_run_at ? _unref(formatDateTime)(task.next_run_at) : '暂无计划'), 1)
                        ])
                      ], 10, _hoisted_9))
                    }), 128))
                  ]),
                  _createVNode(_component_VBtn, {
                    class: "resourceflow-create-task",
                    block: "",
                    variant: "tonal",
                    "prepend-icon": "mdi-plus",
                    onClick: openCreateTask
                  }, {
                    default: _withCtx(() => [...(_cache[56] || (_cache[56] = [
                      _createTextVNode(" 新建任务 ", -1)
                    ]))]),
                    _: 1
                  })
                ]),
                _: 1
              }),
              (selectedTask.value)
                ? (_openBlock(), _createElementBlock("main", _hoisted_12, [
                    _createElementVNode("section", _hoisted_13, [
                      _createElementVNode("div", _hoisted_14, [
                        _createVNode(_component_VAvatar, {
                          color: "primary",
                          variant: "tonal",
                          rounded: "",
                          size: "42"
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, { icon: "mdi-web" })
                          ]),
                          _: 1
                        }),
                        _createElementVNode("div", null, [
                          _createElementVNode("div", _hoisted_15, [
                            _createElementVNode("h2", null, _toDisplayString(selectedTask.value.name), 1),
                            (selectedTask.value.spec_dedup_enabled)
                              ? (_openBlock(), _createBlock(_component_VChip, {
                                  key: 0,
                                  size: "small",
                                  variant: "outlined"
                                }, {
                                  default: _withCtx(() => [...(_cache[57] || (_cache[57] = [
                                    _createTextVNode("下载审批", -1)
                                  ]))]),
                                  _: 1
                                }))
                              : _createCommentVNode("", true),
                            _createVNode(_component_VChip, {
                              color: selectedState.value.color,
                              size: "small",
                              variant: "tonal",
                              "prepend-icon": selectedState.value.icon
                            }, {
                              default: _withCtx(() => [
                                _createTextVNode(_toDisplayString(selectedState.value.text), 1)
                              ]),
                              _: 1
                            }, 8, ["color", "prepend-icon"])
                          ]),
                          _createElementVNode("p", null, _toDisplayString(selectedTask.value.site_name) + " · 最近 " + _toDisplayString(selectedTask.value.last_run ? _unref(formatDateTime)(selectedTask.value.last_run.started_at) : '尚未运行') + " · 下次 " + _toDisplayString(selectedTask.value.next_run_at ? _unref(formatDateTime)(selectedTask.value.next_run_at) : '暂无计划'), 1)
                        ])
                      ]),
                      _createElementVNode("div", _hoisted_16, [
                        _createVNode(_component_VTooltip, { text: "立即刷新" }, {
                          activator: _withCtx(({ props: tipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tipProps, {
                              icon: "mdi-sync",
                              variant: "text",
                              loading: selectedTask.value.operation === 'brush',
                              onClick: _cache[2] || (_cache[2] = $event => (runOperation('brush')))
                            }), null, 16, ["loading"])
                          ]),
                          _: 1
                        }),
                        _createVNode(_component_VTooltip, { text: "检查种子" }, {
                          activator: _withCtx(({ props: tipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tipProps, {
                              icon: "mdi-progress-check",
                              variant: "text",
                              loading: selectedTask.value.operation === 'check',
                              onClick: _cache[3] || (_cache[3] = $event => (runOperation('check')))
                            }), null, 16, ["loading"])
                          ]),
                          _: 1
                        }),
                        _createVNode(_component_VTooltip, {
                          text: selectedTask.value.enabled ? '暂停任务' : '启用任务'
                        }, {
                          activator: _withCtx(({ props: tipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tipProps, {
                              icon: selectedTask.value.enabled ? 'mdi-pause' : 'mdi-play',
                              variant: "text",
                              onClick: toggleSelectedTask
                            }), null, 16, ["icon"])
                          ]),
                          _: 1
                        }, 8, ["text"]),
                        _createVNode(_component_VTooltip, { text: "编辑任务" }, {
                          activator: _withCtx(({ props: tipProps }) => [
                            _createVNode(_component_VBtn, _mergeProps(tipProps, {
                              icon: "mdi-pencil-outline",
                              variant: "text",
                              onClick: openEditTask
                            }), null, 16)
                          ]),
                          _: 1
                        })
                      ])
                    ]),
                    _createVNode(_component_VTabs, {
                      modelValue: activeTab.value,
                      "onUpdate:modelValue": _cache[4] || (_cache[4] = $event => ((activeTab).value = $event)),
                      color: "primary",
                      class: "resourceflow-tabs"
                    }, {
                      default: _withCtx(() => [
                        _createVNode(_component_VTab, { value: "overview" }, {
                          default: _withCtx(() => [...(_cache[58] || (_cache[58] = [
                            _createTextVNode("任务概览", -1)
                          ]))]),
                          _: 1
                        }),
                        _createVNode(_component_VTab, { value: "diagnostics" }, {
                          default: _withCtx(() => [...(_cache[59] || (_cache[59] = [
                            _createTextVNode("运行诊断", -1)
                          ]))]),
                          _: 1
                        }),
                        _createVNode(_component_VTab, { value: "config" }, {
                          default: _withCtx(() => [...(_cache[60] || (_cache[60] = [
                            _createTextVNode("任务配置", -1)
                          ]))]),
                          _: 1
                        })
                      ]),
                      _: 1
                    }, 8, ["modelValue"]),
                    _createVNode(_component_VDivider),
                    _createVNode(_component_VWindow, {
                      modelValue: activeTab.value,
                      "onUpdate:modelValue": _cache[8] || (_cache[8] = $event => ((activeTab).value = $event)),
                      touch: false,
                      class: "resourceflow-window"
                    }, {
                      default: _withCtx(() => [
                        _createVNode(_component_VWindowItem, { value: "overview" }, {
                          default: _withCtx(() => [
                            _createElementVNode("div", _hoisted_17, [
                              _createVNode(_component_VSheet, { class: "resourceflow-stat app-surface-static" }, {
                                default: _withCtx(() => [
                                  _cache[61] || (_cache[61] = _createElementVNode("span", null, "活跃种子", -1)),
                                  _createElementVNode("strong", null, _toDisplayString(selectedTask.value.statistic.active || 0), 1),
                                  _createElementVNode("small", null, _toDisplayString(selectedTask.value.statistic.unarchived || 0) + " 个待归档", 1)
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, { class: "resourceflow-stat app-surface-static" }, {
                                default: _withCtx(() => [
                                  _cache[62] || (_cache[62] = _createElementVNode("span", null, "累计上传 / 下载", -1)),
                                  _createElementVNode("strong", null, _toDisplayString(_unref(formatBytes)(selectedTask.value.statistic.uploaded)) + " / " + _toDisplayString(_unref(formatBytes)(selectedTask.value.statistic.downloaded)), 1),
                                  _cache[63] || (_cache[63] = _createElementVNode("small", null, "当前任务累计", -1))
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, { class: "resourceflow-stat app-surface-static" }, {
                                default: _withCtx(() => [
                                  _cache[64] || (_cache[64] = _createElementVNode("span", null, "当前做种", -1)),
                                  _createElementVNode("strong", null, _toDisplayString(_unref(formatBytes)(selectedTask.value.seeding_size)), 1),
                                  _createElementVNode("small", null, _toDisplayString(taskConfig.value.disksize ? `上限 ${taskConfig.value.disksize} GB` : '未设置体积上限'), 1),
                                  (taskConfig.value.disksize)
                                    ? (_openBlock(), _createBlock(_component_VProgressLinear, {
                                        key: 0,
                                        "model-value": seedingPercent.value,
                                        height: "4",
                                        color: "primary"
                                      }, null, 8, ["model-value"]))
                                    : _createCommentVNode("", true)
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, { class: "resourceflow-stat app-surface-static" }, {
                                default: _withCtx(() => [
                                  _createElementVNode("span", null, _toDisplayString(taskConfig.value.site_ratio_control ? '站点分享率' : '最近刷新'), 1),
                                  _createElementVNode("strong", null, _toDisplayString(taskConfig.value.site_ratio_control ? formatSiteRatio(selectedTask.value.site_ratio) : latestBrushRun.value ? `${latestBrushRun.value.added_count || 0} / ${latestBrushRun.value.source_count || 0}` : '-'), 1),
                                  (taskConfig.value.site_ratio_control)
                                    ? (_openBlock(), _createElementBlock("small", _hoisted_18, _toDisplayString(selectedTask.value.site_ratio?.available ? `目标 ${Number(taskConfig.value.site_ratio_target || 0).toFixed(2)}` : '暂无站点统计数据'), 1))
                                    : (_openBlock(), _createElementBlock("small", _hoisted_19, "新增 / 候选"))
                                ]),
                                _: 1
                              })
                            ]),
                            _createElementVNode("div", _hoisted_20, [
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _createElementVNode("header", _hoisted_21, [
                                    _cache[65] || (_cache[65] = _createElementVNode("div", null, [
                                      _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "运行状态"),
                                      _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "当前任务调度与核心策略")
                                    ], -1)),
                                    _createVNode(_component_VChip, {
                                      color: selectedState.value.color,
                                      size: "small",
                                      variant: "tonal"
                                    }, {
                                      default: _withCtx(() => [
                                        _createTextVNode(_toDisplayString(selectedState.value.text), 1)
                                      ]),
                                      _: 1
                                    }, 8, ["color"])
                                  ]),
                                  _createElementVNode("dl", _hoisted_22, [
                                    _createElementVNode("div", null, [
                                      _cache[66] || (_cache[66] = _createElementVNode("dt", null, "刷新周期", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.cron || `每 ${selectedTask.value.brush_interval} 分钟`), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[67] || (_cache[67] = _createElementVNode("dt", null, "检查周期", -1)),
                                      _createElementVNode("dd", null, "每 " + _toDisplayString(selectedTask.value.check_interval) + " 分钟", 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[68] || (_cache[68] = _createElementVNode("dt", null, "开启时段", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.active_time_range || '全天'), 1)
                                    ]),
                                    (taskConfig.value.site_ratio_control)
                                      ? (_openBlock(), _createElementBlock("div", _hoisted_23, [
                                          _cache[69] || (_cache[69] = _createElementVNode("dt", null, "站点分享率", -1)),
                                          _createElementVNode("dd", null, _toDisplayString(formatSiteRatio(selectedTask.value.site_ratio)) + " / " + _toDisplayString(Number(taskConfig.value.site_ratio_target || 0).toFixed(2)), 1)
                                        ]))
                                      : _createCommentVNode("", true),
                                    _createElementVNode("div", null, [
                                      _cache[70] || (_cache[70] = _createElementVNode("dt", null, "选种来源", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.rss_support ? 'RSS' : '站点列表页'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[71] || (_cache[71] = _createElementVNode("dt", null, "促销要求", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.freeleech === '2xfree' ? '2X 免费' : taskConfig.value.freeleech === 'free' ? '免费' : '全部'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[72] || (_cache[72] = _createElementVNode("dt", null, "删种策略", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.proxy_delete ? `动态 ${taskConfig.value.delete_size_range || '-' } GB` : '满足任一条件'), 1)
                                    ])
                                  ])
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _createElementVNode("header", _hoisted_24, [
                                    _createElementVNode("div", null, [
                                      _cache[73] || (_cache[73] = _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "最近一次刷新", -1)),
                                      _createElementVNode("div", _hoisted_25, _toDisplayString(latestBrushRun.value ? `${_unref(formatDateTime)(latestBrushRun.value.started_at)} · ${_unref(formatDuration)(latestBrushRun.value.started_at, latestBrushRun.value.finished_at)}` : '暂无运行记录'), 1)
                                    ]),
                                    (latestBrushRun.value)
                                      ? (_openBlock(), _createBlock(_component_VChip, {
                                          key: 0,
                                          color: latestBrushRun.value.success === false ? 'error' : 'success',
                                          size: "small",
                                          variant: "tonal"
                                        }, {
                                          default: _withCtx(() => [
                                            _createTextVNode(_toDisplayString(latestBrushRun.value.success === false ? '失败' : '完成'), 1)
                                          ]),
                                          _: 1
                                        }, 8, ["color"]))
                                      : _createCommentVNode("", true)
                                  ]),
                                  _createElementVNode("div", _hoisted_26, [
                                    _createElementVNode("div", null, [
                                      _cache[74] || (_cache[74] = _createElementVNode("span", null, "站点候选", -1)),
                                      _createElementVNode("strong", null, _toDisplayString(latestBrushRun.value?.source_count || 0), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[75] || (_cache[75] = _createElementVNode("span", null, "规则过滤", -1)),
                                      _createElementVNode("strong", null, _toDisplayString(latestBrushRun.value?.filtered_count || 0), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[76] || (_cache[76] = _createElementVNode("span", null, "新增下载", -1)),
                                      _createElementVNode("strong", null, _toDisplayString(latestBrushRun.value?.added_count || 0), 1)
                                    ])
                                  ]),
                                  (latestBrushRun.value?.error)
                                    ? (_openBlock(), _createBlock(_component_VAlert, {
                                        key: 0,
                                        type: "error",
                                        variant: "tonal",
                                        density: "compact"
                                      }, {
                                        default: _withCtx(() => [
                                          _createTextVNode(_toDisplayString(latestBrushRun.value.error), 1)
                                        ]),
                                        _: 1
                                      }))
                                    : _createCommentVNode("", true),
                                  _createVNode(_component_VBtn, {
                                    variant: "text",
                                    color: "primary",
                                    "append-icon": "mdi-arrow-right",
                                    onClick: _cache[5] || (_cache[5] = $event => (activeTab.value = 'diagnostics'))
                                  }, {
                                    default: _withCtx(() => [...(_cache[77] || (_cache[77] = [
                                      _createTextVNode(" 查看运行诊断 ", -1)
                                    ]))]),
                                    _: 1
                                  })
                                ]),
                                _: 1
                              })
                            ]),
                            _createVNode(_component_VSheet, {
                              tag: "section",
                              class: "resourceflow-panel resourceflow-torrents app-surface-static"
                            }, {
                              default: _withCtx(() => [
                                _createElementVNode("header", _hoisted_27, [
                                  _createElementVNode("div", null, [
                                    _createElementVNode("div", _hoisted_28, [
                                      _cache[78] || (_cache[78] = _createElementVNode("span", { class: "text-subtitle-1 font-weight-medium" }, "托管种子", -1)),
                                      _createVNode(_component_VChip, {
                                        size: "x-small",
                                        variant: "tonal"
                                      }, {
                                        default: _withCtx(() => [
                                          _createTextVNode(_toDisplayString(torrentData.value.total), 1)
                                        ]),
                                        _: 1
                                      })
                                    ]),
                                    _cache[79] || (_cache[79] = _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "当前任务独立记录", -1))
                                  ]),
                                  _createVNode(_component_VBtnToggle, {
                                    "model-value": torrentState.value,
                                    mandatory: "",
                                    color: "primary",
                                    density: "compact",
                                    "onUpdate:modelValue": changeTorrentState
                                  }, {
                                    default: _withCtx(() => [
                                      _createVNode(_component_VBtn, { value: "active" }, {
                                        default: _withCtx(() => [...(_cache[80] || (_cache[80] = [
                                          _createTextVNode("活跃", -1)
                                        ]))]),
                                        _: 1
                                      }),
                                      _createVNode(_component_VBtn, { value: "deleted" }, {
                                        default: _withCtx(() => [...(_cache[81] || (_cache[81] = [
                                          _createTextVNode("已删除", -1)
                                        ]))]),
                                        _: 1
                                      }),
                                      _createVNode(_component_VBtn, { value: "all" }, {
                                        default: _withCtx(() => [...(_cache[82] || (_cache[82] = [
                                          _createTextVNode("全部", -1)
                                        ]))]),
                                        _: 1
                                      })
                                    ]),
                                    _: 1
                                  }, 8, ["model-value"])
                                ]),
                                _createVNode(_component_VDataTable, {
                                  class: "resourceflow-torrent-table",
                                  headers: torrentHeaders,
                                  items: torrentData.value.items,
                                  loading: taskLoading.value,
                                  "items-per-page": -1,
                                  "hide-default-footer": "",
                                  density: "comfortable"
                                }, {
                                  "item.title": _withCtx(({ item }) => [
                                    _createElementVNode("div", _hoisted_29, [
                                      _createElementVNode("strong", null, _toDisplayString(item.title || '未知种子'), 1),
                                      _createElementVNode("span", null, _toDisplayString(item.site_name) + " · " + _toDisplayString(_unref(formatDateTime)((item.time || 0) * 1000)), 1)
                                    ])
                                  ]),
                                  "item.status": _withCtx(({ item }) => [
                                    _createVNode(_component_VChip, {
                                      size: "small",
                                      color: item.deleted ? 'secondary' : _unref(torrentProgress)(item) >= 100 ? 'success' : 'info',
                                      variant: "tonal"
                                    }, {
                                      default: _withCtx(() => [
                                        _createTextVNode(_toDisplayString(torrentStateText(item)), 1)
                                      ]),
                                      _: 2
                                    }, 1032, ["color"])
                                  ]),
                                  "item.size": _withCtx(({ item }) => [
                                    _createTextVNode(_toDisplayString(_unref(formatBytes)(item.size)), 1)
                                  ]),
                                  "item.uploaded": _withCtx(({ item }) => [
                                    _createTextVNode(_toDisplayString(_unref(formatBytes)(item.uploaded)), 1)
                                  ]),
                                  "item.ratio": _withCtx(({ item }) => [
                                    _createTextVNode(_toDisplayString(Number(item.ratio || 0).toFixed(2)), 1)
                                  ]),
                                  "item.policy": _withCtx(({ item }) => [
                                    _createTextVNode(_toDisplayString(torrentPolicy(item)), 1)
                                  ]),
                                  "no-data": _withCtx(() => [...(_cache[83] || (_cache[83] = [
                                    _createElementVNode("div", { class: "resourceflow-table-empty" }, "当前筛选下没有种子记录", -1)
                                  ]))]),
                                  _: 1
                                }, 8, ["items", "loading"]),
                                _createElementVNode("div", _hoisted_30, [
                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(torrentData.value.items, (item) => {
                                    return (_openBlock(), _createElementBlock("article", {
                                      key: `${item.task_id}-${item.title}-${item.time}`,
                                      class: "resourceflow-mobile-torrent"
                                    }, [
                                      _createElementVNode("div", _hoisted_31, [
                                        _createElementVNode("strong", null, _toDisplayString(item.title || '未知种子'), 1),
                                        _createVNode(_component_VChip, {
                                          size: "x-small",
                                          variant: "tonal"
                                        }, {
                                          default: _withCtx(() => [
                                            _createTextVNode(_toDisplayString(torrentStateText(item)), 1)
                                          ]),
                                          _: 2
                                        }, 1024)
                                      ]),
                                      _createElementVNode("div", _hoisted_32, [
                                        _createElementVNode("span", null, _toDisplayString(_unref(formatBytes)(item.size)), 1),
                                        _createElementVNode("span", null, "上传 " + _toDisplayString(_unref(formatBytes)(item.uploaded)), 1),
                                        _createElementVNode("span", null, "分享率 " + _toDisplayString(Number(item.ratio || 0).toFixed(2)), 1)
                                      ]),
                                      _createElementVNode("div", _hoisted_33, _toDisplayString(torrentPolicy(item)), 1)
                                    ]))
                                  }), 128)),
                                  (!torrentData.value.items.length)
                                    ? (_openBlock(), _createElementBlock("div", _hoisted_34, "当前筛选下没有种子记录"))
                                    : _createCommentVNode("", true)
                                ]),
                                (totalTorrentPages.value > 1)
                                  ? (_openBlock(), _createBlock(_component_VPagination, {
                                      key: 0,
                                      "model-value": torrentPage.value,
                                      length: totalTorrentPages.value,
                                      "total-visible": 5,
                                      density: "comfortable",
                                      "onUpdate:modelValue": changeTorrentPage
                                    }, null, 8, ["model-value", "length"]))
                                  : _createCommentVNode("", true)
                              ]),
                              _: 1
                            })
                          ]),
                          _: 1
                        }),
                        _createVNode(_component_VWindowItem, { value: "diagnostics" }, {
                          default: _withCtx(() => [
                            _createElementVNode("div", _hoisted_35, [
                              _createElementVNode("div", null, [
                                _createElementVNode("div", _hoisted_36, _toDisplayString(latestBrushRun.value ? `刷流刷新 #${latestBrushRun.value.id.slice(0, 8)}` : '暂无刷流刷新记录'), 1),
                                _createElementVNode("div", _hoisted_37, _toDisplayString(latestBrushRun.value ? `${_unref(formatDateTime)(latestBrushRun.value.started_at)} · ${_unref(formatDuration)(latestBrushRun.value.started_at, latestBrushRun.value.finished_at)}` : '执行一次任务后将显示筛选流水线和过滤原因'), 1)
                              ]),
                              (latestBrushRun.value)
                                ? (_openBlock(), _createBlock(_component_VChip, {
                                    key: 0,
                                    color: latestBrushRun.value.success === false ? 'error' : 'success',
                                    variant: "tonal"
                                  }, {
                                    default: _withCtx(() => [
                                      _createTextVNode(_toDisplayString(latestBrushRun.value.success === false ? '失败' : '完成'), 1)
                                    ]),
                                    _: 1
                                  }, 8, ["color"]))
                                : _createCommentVNode("", true)
                            ]),
                            _createElementVNode("div", _hoisted_38, [
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _cache[84] || (_cache[84] = _createElementVNode("header", { class: "resourceflow-panel__head" }, [
                                    _createElementVNode("div", null, [
                                      _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "选种流水线"),
                                      _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "本轮候选在各阶段的剩余数量")
                                    ])
                                  ], -1)),
                                  _createElementVNode("ol", _hoisted_39, [
                                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(pipelineStages.value, (stage, index) => {
                                      return (_openBlock(), _createElementBlock("li", {
                                        key: stage.title
                                      }, [
                                        _createElementVNode("span", _hoisted_40, _toDisplayString(index + 1), 1),
                                        _createElementVNode("div", null, [
                                          _createElementVNode("strong", null, _toDisplayString(stage.title), 1),
                                          _createElementVNode("span", null, _toDisplayString(stage.detail), 1)
                                        ]),
                                        _createVNode(_component_VChip, {
                                          size: "small",
                                          variant: "tonal"
                                        }, {
                                          default: _withCtx(() => [
                                            _createTextVNode(_toDisplayString(stage.count), 1)
                                          ]),
                                          _: 2
                                        }, 1024)
                                      ]))
                                    }), 128))
                                  ])
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _cache[85] || (_cache[85] = _createElementVNode("header", { class: "resourceflow-panel__head" }, [
                                    _createElementVNode("div", null, [
                                      _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "过滤原因"),
                                      _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "本轮未进入下载器的候选分布")
                                    ])
                                  ], -1)),
                                  (reasonEntries.value.length)
                                    ? (_openBlock(), _createElementBlock("div", _hoisted_41, [
                                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(reasonEntries.value, (item) => {
                                          return (_openBlock(), _createElementBlock("div", {
                                            key: item.label,
                                            class: "resourceflow-reason"
                                          }, [
                                            _createElementVNode("div", null, [
                                              _createElementVNode("span", null, _toDisplayString(item.label), 1),
                                              _createElementVNode("strong", null, _toDisplayString(item.count), 1)
                                            ]),
                                            _createElementVNode("span", _hoisted_42, [
                                              _createElementVNode("i", {
                                                style: _normalizeStyle({ width: `${(item.count / maxReasonCount.value) * 100}%` })
                                              }, null, 4)
                                            ])
                                          ]))
                                        }), 128))
                                      ]))
                                    : (_openBlock(), _createElementBlock("div", _hoisted_43, "本轮没有记录过滤原因"))
                                ]),
                                _: 1
                              })
                            ]),
                            _createVNode(_component_VSheet, {
                              tag: "section",
                              class: "resourceflow-panel app-surface-static"
                            }, {
                              default: _withCtx(() => [
                                _cache[86] || (_cache[86] = _createElementVNode("header", { class: "resourceflow-panel__head" }, [
                                  _createElementVNode("div", null, [
                                    _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "最近事件"),
                                    _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "刷流刷新与种子检查独立记录")
                                  ])
                                ], -1)),
                                _createElementVNode("div", _hoisted_44, [
                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(taskRuns.value, (run) => {
                                    return (_openBlock(), _createElementBlock("article", {
                                      key: run.id
                                    }, [
                                      _createVNode(_component_VIcon, {
                                        icon: run.success === false ? 'mdi-alert-circle-outline' : run.kind === 'brush' ? 'mdi-sync' : 'mdi-progress-check',
                                        color: run.success === false ? 'error' : run.kind === 'brush' ? 'primary' : 'info'
                                      }, null, 8, ["icon", "color"]),
                                      _createElementVNode("div", null, [
                                        _createElementVNode("strong", null, _toDisplayString(run.kind === 'brush' ? '刷流刷新' : '种子检查'), 1),
                                        _createElementVNode("span", null, _toDisplayString(_unref(formatDateTime)(run.started_at)) + " · " + _toDisplayString(_unref(formatDuration)(run.started_at, run.finished_at)) + " · " + _toDisplayString(run.kind === 'brush' ? `新增 ${run.added_count || 0}，过滤 ${run.filtered_count || 0}` : `活跃 ${run.active_count || 0}，删除 ${run.deleted_count || 0}`), 1),
                                        (run.error)
                                          ? (_openBlock(), _createElementBlock("span", _hoisted_45, _toDisplayString(run.error), 1))
                                          : _createCommentVNode("", true)
                                      ])
                                    ]))
                                  }), 128)),
                                  (!taskRuns.value.length)
                                    ? (_openBlock(), _createElementBlock("div", _hoisted_46, "暂无运行事件"))
                                    : _createCommentVNode("", true)
                                ])
                              ]),
                              _: 1
                            })
                          ]),
                          _: 1
                        }),
                        _createVNode(_component_VWindowItem, { value: "config" }, {
                          default: _withCtx(() => [
                            _createElementVNode("div", _hoisted_47, [
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _cache[100] || (_cache[100] = _createElementVNode("header", { class: "resourceflow-panel__head" }, [
                                    _createElementVNode("div", null, [
                                      _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "任务规则"),
                                      _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "当前服务端生效配置")
                                    ])
                                  ], -1)),
                                  _createElementVNode("dl", _hoisted_48, [
                                    _createElementVNode("div", null, [
                                      _cache[87] || (_cache[87] = _createElementVNode("dt", null, "任务状态", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(selectedTask.value.enabled ? '启用' : '暂停'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[88] || (_cache[88] = _createElementVNode("dt", null, "通知", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.notify ? '发送' : '关闭'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[89] || (_cache[89] = _createElementVNode("dt", null, "站点", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(selectedTask.value.site_name), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[90] || (_cache[90] = _createElementVNode("dt", null, "下载器", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(selectedTask.value.downloader), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[91] || (_cache[91] = _createElementVNode("dt", null, "种子大小", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.size || '不限'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[92] || (_cache[92] = _createElementVNode("dt", null, "做种人数", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.seeder || '不限'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[93] || (_cache[93] = _createElementVNode("dt", null, "发布时间", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.pubtime ? `${taskConfig.value.pubtime} 分钟` : '不限'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[94] || (_cache[94] = _createElementVNode("dt", null, "排除 H&R", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.hr === 'yes' ? '是' : '否'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[95] || (_cache[95] = _createElementVNode("dt", null, "包含规则", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.include || '无'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[96] || (_cache[96] = _createElementVNode("dt", null, "排除规则", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.exclude || '无'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[97] || (_cache[97] = _createElementVNode("dt", null, "保种上限", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.disksize ? `${taskConfig.value.disksize} GB` : '不限'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[98] || (_cache[98] = _createElementVNode("dt", null, "目标分享率", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.site_ratio_control ? Number(taskConfig.value.site_ratio_target || 0).toFixed(2) : '关闭'), 1)
                                    ]),
                                    _createElementVNode("div", null, [
                                      _cache[99] || (_cache[99] = _createElementVNode("dt", null, "归档天数", -1)),
                                      _createElementVNode("dd", null, _toDisplayString(taskConfig.value.auto_archive_days || '不自动归档'), 1)
                                    ])
                                  ])
                                ]),
                                _: 1
                              }),
                              _createVNode(_component_VSheet, {
                                tag: "section",
                                class: "resourceflow-panel app-surface-static"
                              }, {
                                default: _withCtx(() => [
                                  _cache[107] || (_cache[107] = _createElementVNode("header", { class: "resourceflow-panel__head" }, [
                                    _createElementVNode("div", null, [
                                      _createElementVNode("div", { class: "text-subtitle-1 font-weight-medium" }, "任务数据"),
                                      _createElementVNode("div", { class: "text-body-2 text-medium-emphasis" }, "以下操作只影响当前任务")
                                    ])
                                  ], -1)),
                                  _createElementVNode("div", _hoisted_49, [
                                    _createElementVNode("div", null, [
                                      _cache[102] || (_cache[102] = _createElementVNode("strong", null, "清除统计与记录", -1)),
                                      _cache[103] || (_cache[103] = _createElementVNode("span", null, "下载器中的任务标签种子会在下次检查时重新纳入", -1)),
                                      _createVNode(_component_VBtn, {
                                        color: "warning",
                                        variant: "tonal",
                                        "prepend-icon": "mdi-eraser",
                                        onClick: _cache[6] || (_cache[6] = $event => (clearDialog.value = true))
                                      }, {
                                        default: _withCtx(() => [...(_cache[101] || (_cache[101] = [
                                          _createTextVNode("清除数据", -1)
                                        ]))]),
                                        _: 1
                                      })
                                    ]),
                                    _createVNode(_component_VDivider),
                                    _createElementVNode("div", null, [
                                      _cache[105] || (_cache[105] = _createElementVNode("strong", null, "删除任务", -1)),
                                      _cache[106] || (_cache[106] = _createElementVNode("span", null, "存在活跃种子时后端会拒绝删除，避免留下失管任务", -1)),
                                      _createVNode(_component_VBtn, {
                                        color: "error",
                                        variant: "tonal",
                                        "prepend-icon": "mdi-delete-outline",
                                        onClick: _cache[7] || (_cache[7] = $event => (deleteDialog.value = true))
                                      }, {
                                        default: _withCtx(() => [...(_cache[104] || (_cache[104] = [
                                          _createTextVNode("删除任务", -1)
                                        ]))]),
                                        _: 1
                                      })
                                    ])
                                  ])
                                ]),
                                _: 1
                              })
                            ])
                          ]),
                          _: 1
                        })
                      ]),
                      _: 1
                    }, 8, ["modelValue"])
                  ]))
                : _createCommentVNode("", true)
            ])
          ], 64)),
    _createVNode(TaskEditorDialog, {
      modelValue: editorOpen.value,
      "onUpdate:modelValue": _cache[9] || (_cache[9] = $event => ((editorOpen).value = $event)),
      task: editorTask.value,
      sites: status.value.options.sites,
      downloaders: status.value.options.downloaders,
      "download-categories": status.value.options.download_categories || [],
      "global-dynamic-delete": Boolean(status.value.global_proxy_delete),
      saving: saving.value,
      onSave: saveTask,
      onDedupSettings: openSettings
    }, null, 8, ["modelValue", "task", "sites", "downloaders", "download-categories", "global-dynamic-delete", "saving"]),
    _createVNode(_component_VDialog, {
      modelValue: settingsDialog.value,
      "onUpdate:modelValue": _cache[40] || (_cache[40] = $event => ((settingsDialog).value = $event)),
      width: _ctx.$vuetify.display.xs ? '100vw' : '94vw',
      "max-width": _ctx.$vuetify.display.xs ? '100vw' : '80rem',
      height: _ctx.$vuetify.display.xs ? '100dvh' : '92dvh',
      fullscreen: _ctx.$vuetify.display.xs,
      persistent: saving.value,
      scrollable: ""
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VCard, { class: "channel-dedup__card" }, {
          default: _withCtx(() => [
            _createVNode(_component_VCardTitle, { class: "channel-dedup__title" }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-tune-variant",
                  color: "primary"
                }),
                _cache[108] || (_cache[108] = _createElementVNode("span", null, "全局设置", -1))
              ]),
              _: 1
            }),
            _createVNode(_component_VCardText, { class: "channel-dedup__body global-settings__body" }, {
              default: _withCtx(() => [
                (settingsError.value || channelDedupError.value)
                  ? (_openBlock(), _createBlock(_component_VAlert, {
                      key: 0,
                      type: "error",
                      variant: "tonal",
                      density: "compact"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(settingsError.value || channelDedupError.value), 1)
                      ]),
                      _: 1
                    }))
                  : _createCommentVNode("", true),
                _createElementVNode("div", _hoisted_50, [
                  _createVNode(_component_VProgressLinear, {
                    class: _normalizeClass({ 'global-settings__progress--idle': !loading.value && !channelDedupLoading.value }),
                    indeterminate: ""
                  }, null, 8, ["class"])
                ]),
                _createElementVNode("section", _hoisted_51, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-cog-outline" }),
                    _cache[109] || (_cache[109] = _createTextVNode("基础", -1))
                  ]),
                  _createElementVNode("div", _hoisted_52, [
                    _createVNode(_component_VSwitch, {
                      modelValue: settingsDraft.value.enabled,
                      "onUpdate:modelValue": _cache[10] || (_cache[10] = $event => ((settingsDraft.value.enabled) = $event)),
                      label: "启用插件",
                      color: "primary",
                      density: "compact",
                      "hide-details": "",
                      inset: ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VSwitch, {
                      modelValue: settingsDraft.value.show_sidebar_nav,
                      "onUpdate:modelValue": _cache[11] || (_cache[11] = $event => ((settingsDraft.value.show_sidebar_nav) = $event)),
                      label: "显示侧栏入口",
                      color: "primary",
                      density: "compact",
                      "hide-details": "",
                      inset: ""
                    }, null, 8, ["modelValue"])
                  ])
                ]),
                _createElementVNode("section", _hoisted_53, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-gauge" }),
                    _cache[110] || (_cache[110] = _createTextVNode("运行限额与删种", -1))
                  ]),
                  _createElementVNode("div", _hoisted_54, [
                    _createVNode(_component_VSwitch, {
                      modelValue: settingsDraft.value.global_proxy_delete,
                      "onUpdate:modelValue": _cache[12] || (_cache[12] = $event => ((settingsDraft.value.global_proxy_delete) = $event)),
                      label: "全局动态删种",
                      color: "primary",
                      density: "compact",
                      "hide-details": "",
                      inset: ""
                    }, null, 8, ["modelValue"]),
                    (settingsDraft.value.global_proxy_delete)
                      ? (_openBlock(), _createBlock(_component_VTextField, {
                          key: 0,
                          modelValue: settingsDraft.value.global_delete_size_range,
                          "onUpdate:modelValue": _cache[13] || (_cache[13] = $event => ((settingsDraft.value.global_delete_size_range) = $event)),
                          label: "全局动态删种阈值（GB）",
                          placeholder: "50-100",
                          density: "comfortable",
                          clearable: "",
                          "hide-details": ""
                        }, null, 8, ["modelValue"]))
                      : _createCommentVNode("", true)
                  ]),
                  _createElementVNode("div", _hoisted_55, [
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.global_disksize,
                      "onUpdate:modelValue": _cache[14] || (_cache[14] = $event => ((settingsDraft.value.global_disksize) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      label: "全局保种体积（GB）",
                      density: "comfortable",
                      clearable: "",
                      "hide-details": ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.global_maxdlcount,
                      "onUpdate:modelValue": _cache[15] || (_cache[15] = $event => ((settingsDraft.value.global_maxdlcount) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      label: "全局同时下载任务数",
                      density: "comfortable",
                      clearable: "",
                      "hide-details": ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.global_maxupspeed,
                      "onUpdate:modelValue": _cache[16] || (_cache[16] = $event => ((settingsDraft.value.global_maxupspeed) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      label: "全局总上传带宽（KB/s）",
                      density: "comfortable",
                      clearable: "",
                      "hide-details": ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.global_maxdlspeed,
                      "onUpdate:modelValue": _cache[17] || (_cache[17] = $event => ((settingsDraft.value.global_maxdlspeed) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      label: "全局总下载带宽（KB/s）",
                      density: "comfortable",
                      clearable: "",
                      "hide-details": ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.shared_slow_download_minutes,
                      "onUpdate:modelValue": _cache[18] || (_cache[18] = $event => ((settingsDraft.value.shared_slow_download_minutes) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "1",
                      max: "1440",
                      step: "1",
                      suffix: "分钟",
                      label: "下载低速观察时长",
                      density: "comfortable",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.shared_min_download_kib_s,
                      "onUpdate:modelValue": _cache[19] || (_cache[19] = $event => ((settingsDraft.value.shared_min_download_kib_s) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      max: "1048576",
                      step: "1",
                      suffix: "KiB/s",
                      label: "下载最低平均速度",
                      density: "comfortable",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue"])
                  ])
                ]),
                _createElementVNode("section", _hoisted_56, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-calendar-clock-outline" }),
                    _cache[111] || (_cache[111] = _createTextVNode("播出日期规则", -1))
                  ]),
                  _createElementVNode("div", _hoisted_57, [
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.recent_missing_date_tolerance_days,
                      "onUpdate:modelValue": _cache[20] || (_cache[20] = $event => ((settingsDraft.value.recent_missing_date_tolerance_days) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "1",
                      max: "30",
                      step: "1",
                      label: "缺失日期容差天数",
                      hint: "仅在 TMDB、豆瓣都没有逐集日期时使用",
                      "persistent-hint": "",
                      density: "comfortable",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VTextField, {
                      modelValue: settingsDraft.value.recent_air_timezone_grace_days,
                      "onUpdate:modelValue": _cache[21] || (_cache[21] = $event => ((settingsDraft.value.recent_air_timezone_grace_days) = $event)),
                      modelModifiers: { number: true },
                      type: "number",
                      min: "0",
                      max: "14",
                      step: "1",
                      suffix: "天",
                      label: "时差 / 字幕延迟宽限",
                      hint: "仅非国产剧生效；在任务的最近播出窗口上额外增加天数，设为 0 可关闭",
                      "persistent-hint": "",
                      density: "comfortable",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue"]),
                    _createElementVNode("div", _hoisted_58, [
                      _createVNode(_component_VSwitch, {
                        modelValue: settingsDraft.value.recent_missing_date_ai_enabled,
                        "onUpdate:modelValue": _cache[22] || (_cache[22] = $event => ((settingsDraft.value.recent_missing_date_ai_enabled) = $event)),
                        label: "启用 AI 官方排播核验",
                        color: "primary",
                        density: "compact",
                        "hide-details": "",
                        inset: ""
                      }, null, 8, ["modelValue"])
                    ])
                  ]),
                  (settingsDraft.value.recent_missing_date_ai_enabled)
                    ? (_openBlock(), _createElementBlock("div", _hoisted_59, [
                        _createVNode(_component_VTextField, {
                          modelValue: settingsDraft.value.recent_ai_api_base_url,
                          "onUpdate:modelValue": _cache[23] || (_cache[23] = $event => ((settingsDraft.value.recent_ai_api_base_url) = $event)),
                          label: "AI API Base URL",
                          placeholder: "https://api.openai.com/v1",
                          hint: "使用兼容 Chat Completions 的接口",
                          "persistent-hint": "",
                          density: "comfortable",
                          "hide-details": "auto"
                        }, null, 8, ["modelValue"]),
                        _createVNode(_component_VTextField, {
                          modelValue: settingsDraft.value.recent_ai_model,
                          "onUpdate:modelValue": _cache[24] || (_cache[24] = $event => ((settingsDraft.value.recent_ai_model) = $event)),
                          label: "AI 模型名称",
                          placeholder: "模型 ID",
                          density: "comfortable",
                          "hide-details": "auto"
                        }, null, 8, ["modelValue"]),
                        _createVNode(_component_VTextField, {
                          modelValue: settingsDraft.value.recent_ai_api_key,
                          "onUpdate:modelValue": _cache[25] || (_cache[25] = $event => ((settingsDraft.value.recent_ai_api_key) = $event)),
                          type: "password",
                          autocomplete: "new-password",
                          label: settingsDraft.value.recent_ai_api_key_set ? 'API Key（已保存，留空保持不变）' : 'AI API Key',
                          density: "comfortable",
                          "hide-details": "auto"
                        }, null, 8, ["modelValue", "label"]),
                        (settingsDraft.value.recent_ai_api_key_set)
                          ? (_openBlock(), _createBlock(_component_VCheckbox, {
                              key: 0,
                              modelValue: settingsDraft.value.recent_ai_api_key_clear,
                              "onUpdate:modelValue": _cache[26] || (_cache[26] = $event => ((settingsDraft.value.recent_ai_api_key_clear) = $event)),
                              label: "清除已保存 API Key",
                              color: "primary",
                              density: "compact",
                              "hide-details": ""
                            }, null, 8, ["modelValue"]))
                          : _createCommentVNode("", true)
                      ]))
                    : _createCommentVNode("", true)
                ]),
                _createElementVNode("section", _hoisted_60, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-filter-check-outline" }),
                    _cache[112] || (_cache[112] = _createTextVNode("过滤优先级规则", -1))
                  ]),
                  _createElementVNode("div", _hoisted_61, [
                    _createVNode(_component_VSwitch, {
                      modelValue: settingsDraft.value.global_torrent_blacklist_enabled,
                      "onUpdate:modelValue": _cache[27] || (_cache[27] = $event => ((settingsDraft.value.global_torrent_blacklist_enabled) = $event)),
                      label: "种子黑名单",
                      hint: "开启共享下载审批的任务站点之间，按完整种子名称排重",
                      "persistent-hint": "",
                      color: "primary",
                      density: "compact",
                      inset: ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VSwitch, {
                      modelValue: settingsDraft.value.hide_priority_filter_records,
                      "onUpdate:modelValue": _cache[28] || (_cache[28] = $event => ((settingsDraft.value.hide_priority_filter_records) = $event)),
                      label: "不显示优先级规则过滤记录",
                      color: "primary",
                      density: "compact",
                      inset: "",
                      "hide-details": ""
                    }, null, 8, ["modelValue"]),
                    _createVNode(_component_VSelect, {
                      modelValue: settingsDraft.value.douban_only_action,
                      "onUpdate:modelValue": _cache[29] || (_cache[29] = $event => ((settingsDraft.value.douban_only_action) = $event)),
                      items: doubanOnlyActions,
                      class: "global-settings__selection-policy",
                      label: "当仅豆瓣可识别时",
                      density: "comfortable",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  (sharedHost.value)
                    ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                        _cache[114] || (_cache[114] = _createElementVNode("h4", { class: "text-subtitle-2" }, "MoviePilot 优先级规则组", -1)),
                        _cache[115] || (_cache[115] = _createElementVNode("p", { class: "text-body-2 text-medium-emphasis" }, " 选择规则组即可；协调端会按 MoviePilot 识别出的媒体类型和整理类别自动应用适用规则。 ", -1)),
                        (priorityGroupOptions.value.length)
                          ? (_openBlock(), _createBlock(_component_VSelect, {
                              key: 0,
                              modelValue: channelDedupDraft.value.priority_groups,
                              "onUpdate:modelValue": _cache[30] || (_cache[30] = $event => ((channelDedupDraft.value.priority_groups) = $event)),
                              items: priorityGroupOptions.value,
                              "item-title": "name",
                              "item-value": "name",
                              label: "MoviePilot 优先级规则组",
                              multiple: "",
                              chips: "",
                              "closable-chips": "",
                              density: "comfortable",
                              "hide-details": ""
                            }, null, 8, ["modelValue", "items"]))
                          : _createCommentVNode("", true),
                        (priorityGroupOptions.value.some(option => channelDedupDraft.value.priority_groups.includes(option.name)))
                          ? (_openBlock(), _createElementBlock("div", _hoisted_62, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(priorityGroupOptions.value.filter(item => channelDedupDraft.value.priority_groups.includes(item.name)), (option) => {
                                return (_openBlock(), _createBlock(_component_VSelect, {
                                  key: `mode-${option.name}`,
                                  modelValue: channelDedupDraft.value.priority_modes[option.name],
                                  "onUpdate:modelValue": $event => ((channelDedupDraft.value.priority_modes[option.name]) = $event),
                                  label: `${option.name} 仲裁模式`,
                                  items: [
                    { title: '严格逐级升级', value: 'strict_upgrade' },
                    { title: '多档并行下载', value: 'parallel_tiers' },
                  ],
                                  density: "comfortable",
                                  "hide-details": ""
                                }, null, 8, ["modelValue", "onUpdate:modelValue", "label"]))
                              }), 128))
                            ]))
                          : (_openBlock(), _createBlock(_component_VAlert, {
                              key: 2,
                              type: "warning",
                              variant: "tonal"
                            }, {
                              default: _withCtx(() => [...(_cache[113] || (_cache[113] = [
                                _createTextVNode(" MoviePilot 尚未配置优先级规则组，当前不能启用逐集优先级升级。 ", -1)
                              ]))]),
                              _: 1
                            }))
                      ], 64))
                    : _createCommentVNode("", true)
                ]),
                _createElementVNode("section", _hoisted_63, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-shield-link-variant-outline" }),
                    _cache[116] || (_cache[116] = _createTextVNode("共享下载审批", -1))
                  ]),
                  (settingsDialog.value)
                    ? (_openBlock(), _createBlock(SharedSettingsPanel, {
                        key: 0,
                        ref_key: "sharedSettingsPanel",
                        ref: sharedSettingsPanel,
                        mode: "settings",
                        api: __props.api,
                        "plugin-base": pluginBase.value,
                        onHostChange: _cache[31] || (_cache[31] = $event => (sharedHost.value = $event)),
                        onPolicySynced: _cache[32] || (_cache[32] = $event => (loadChannelDedup())),
                        onRoleChange: _cache[33] || (_cache[33] = $event => (sharedRole.value = $event)),
                        onTestResult: _cache[34] || (_cache[34] = $event => (settingsTestFeedback.value = $event))
                      }, null, 8, ["api", "plugin-base"]))
                    : _createCommentVNode("", true)
                ]),
                _createElementVNode("section", _hoisted_64, [
                  _createElementVNode("h3", null, [
                    _createVNode(_component_VIcon, { icon: "mdi-tag-multiple-outline" }),
                    _cache[117] || (_cache[117] = _createTextVNode("规范媒体身份绑定", -1))
                  ]),
                  _createElementVNode("div", _hoisted_65, [
                    _createVNode(_component_VTextarea, {
                      modelValue: channelDedupDraft.value.identity_aliases,
                      "onUpdate:modelValue": _cache[35] || (_cache[35] = $event => ((channelDedupDraft.value.identity_aliases) = $event)),
                      label: "剧集身份绑定",
                      placeholder: "剧名或别名 = 规范 TMDB ID\nTMDB 336181 = 336292\nDOUBAN:12345 = 336292",
                      rows: "2",
                      hint: "可填写名称、TMDB 旧 ID 或 DOUBAN:豆瓣ID 映射；共享审批启用后由协调端统一维护并下发",
                      "persistent-hint": "",
                      disabled: !settingsReady.value || (sharedRole.value.enabled && !sharedRole.value.host_coordinator),
                      density: "comfortable",
                      "auto-grow": "",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue", "disabled"]),
                    _createVNode(_component_VTextarea, {
                      modelValue: channelDedupDraft.value.movie_identity_aliases,
                      "onUpdate:modelValue": _cache[36] || (_cache[36] = $event => ((channelDedupDraft.value.movie_identity_aliases) = $event)),
                      label: "电影身份绑定",
                      placeholder: "电影名或别名 = 规范 TMDB ID\nTMDB 123456 = 234567\nDOUBAN:12345 = 234567",
                      rows: "2",
                      hint: "名称、TMDB 旧 ID 和豆瓣 ID 映射共用此处配置",
                      "persistent-hint": "",
                      disabled: !settingsReady.value || (sharedRole.value.enabled && !sharedRole.value.host_coordinator),
                      density: "comfortable",
                      "auto-grow": "",
                      "hide-details": "auto"
                    }, null, 8, ["modelValue", "disabled"])
                  ])
                ])
              ]),
              _: 1
            }),
            _createElementVNode("footer", _hoisted_66, [
              _createElementVNode("div", _hoisted_67, [
                (settingsTestFeedback.value)
                  ? (_openBlock(), _createElementBlock("div", {
                      key: 0,
                      class: "global-settings__test-feedback",
                      "data-tone": settingsTestFeedback.value.type,
                      role: "status"
                    }, [
                      _createVNode(_component_VIcon, {
                        icon: settingsTestFeedback.value.success ? 'mdi-check-circle-outline' : 'mdi-alert-circle-outline',
                        size: "18"
                      }, null, 8, ["icon"]),
                      _createElementVNode("span", null, _toDisplayString(settingsTestFeedback.value.message), 1)
                    ], 8, _hoisted_68))
                  : _createCommentVNode("", true),
                _createVNode(_component_VTooltip, { text: "测试审批连接" }, {
                  activator: _withCtx(({ props: tip }) => [
                    _createVNode(_component_VBtn, _mergeProps(tip, {
                      "aria-label": "测试审批连接",
                      variant: "text",
                      icon: _ctx.$vuetify.display.xs ? 'mdi-connection' : undefined,
                      "prepend-icon": _ctx.$vuetify.display.xs ? undefined : 'mdi-connection',
                      disabled: saving.value || !sharedSettingsPanel.value?.ready || sharedSettingsPanel.value?.busy || !sharedSettingsPanel.value?.canTest,
                      loading: sharedSettingsPanel.value?.busy,
                      onClick: _cache[37] || (_cache[37] = $event => (sharedSettingsPanel.value?.test()))
                    }), {
                      default: _withCtx(() => [
                        (_ctx.$vuetify.display.xs)
                          ? (_openBlock(), _createBlock(_component_VIcon, {
                              key: 0,
                              icon: "mdi-connection"
                            }))
                          : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                              _createTextVNode("测试审批连接")
                            ], 64))
                      ]),
                      _: 1
                    }, 16, ["icon", "prepend-icon", "disabled", "loading"])
                  ]),
                  _: 1
                }),
                _createVNode(_component_VTooltip, { text: "刷新共享状态" }, {
                  activator: _withCtx(({ props: tip }) => [
                    _createVNode(_component_VBtn, _mergeProps(tip, {
                      icon: "mdi-refresh",
                      "aria-label": "刷新共享状态",
                      variant: "text",
                      disabled: saving.value || sharedSettingsPanel.value?.busy,
                      onClick: _cache[38] || (_cache[38] = $event => (sharedSettingsPanel.value?.refresh()))
                    }), null, 16, ["disabled"])
                  ]),
                  _: 1
                })
              ]),
              _createElementVNode("div", _hoisted_69, [
                _createVNode(_component_VBtn, {
                  variant: "text",
                  disabled: saving.value || sharedSettingsPanel.value?.busy,
                  onClick: _cache[39] || (_cache[39] = $event => (settingsDialog.value = false))
                }, {
                  default: _withCtx(() => [...(_cache[118] || (_cache[118] = [
                    _createTextVNode("关闭", -1)
                  ]))]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode(_component_VBtn, {
                  color: "primary",
                  variant: "flat",
                  loading: saving.value,
                  disabled: !settingsReady.value || channelDedupLoading.value || sharedSettingsPanel.value?.busy,
                  onClick: saveSettings
                }, {
                  default: _withCtx(() => [...(_cache[119] || (_cache[119] = [
                    _createTextVNode("保存设置", -1)
                  ]))]),
                  _: 1
                }, 8, ["loading", "disabled"])
              ])
            ])
          ]),
          _: 1
        })
      ]),
      _: 1
    }, 8, ["modelValue", "width", "max-width", "height", "fullscreen", "persistent"]),
    _createVNode(_component_VDialog, {
      modelValue: channelDedupDialog.value,
      "onUpdate:modelValue": _cache[45] || (_cache[45] = $event => ((channelDedupDialog).value = $event)),
      width: _ctx.$vuetify.display.xs ? '100vw' : '94vw',
      "max-width": _ctx.$vuetify.display.xs ? '100vw' : '80rem',
      height: _ctx.$vuetify.display.xs ? '100dvh' : '92dvh',
      fullscreen: _ctx.$vuetify.display.xs,
      scrollable: ""
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VCard, { class: "channel-dedup__card" }, {
          default: _withCtx(() => [
            _createVNode(_component_VCardTitle, { class: "channel-dedup__title" }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-send",
                  color: "primary"
                }),
                _cache[120] || (_cache[120] = _createElementVNode("span", null, "共享下载审批", -1)),
                _createVNode(_component_VSpacer),
                (approvalLoading.value)
                  ? (_openBlock(), _createBlock(_component_VTooltip, {
                      key: 0,
                      text: "加载中"
                    }, {
                      activator: _withCtx(({ props: tip }) => [
                        _createVNode(_component_VProgressCircular, _mergeProps(tip, {
                          indeterminate: "",
                          color: "primary",
                          size: 20,
                          width: 2,
                          "aria-label": "加载中",
                          class: "channel-dedup__loading"
                        }), null, 16)
                      ]),
                      _: 1
                    }))
                  : _createCommentVNode("", true),
                _createVNode(_component_VTooltip, { text: "刷新资源记录" }, {
                  activator: _withCtx(({ props: tip }) => [
                    _createVNode(_component_VBtn, _mergeProps(tip, {
                      icon: "mdi-refresh",
                      variant: "text",
                      "aria-label": "刷新资源记录",
                      onClick: refreshApprovalRecords
                    }), null, 16)
                  ]),
                  _: 1
                }),
                _createVNode(_component_VTooltip, { text: "关闭" }, {
                  activator: _withCtx(({ props: tip }) => [
                    _createVNode(_component_VBtn, _mergeProps(tip, {
                      icon: "mdi-close",
                      variant: "text",
                      "aria-label": "关闭共享下载审批",
                      onClick: _cache[41] || (_cache[41] = $event => (channelDedupDialog.value = false))
                    }), null, 16)
                  ]),
                  _: 1
                })
              ]),
              _: 1
            }),
            _createVNode(_component_VCardText, { class: "channel-dedup__body" }, {
              default: _withCtx(() => [
                (channelDedupError.value)
                  ? (_openBlock(), _createBlock(_component_VAlert, {
                      key: 0,
                      type: "error",
                      variant: "tonal",
                      density: "compact"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(channelDedupError.value), 1)
                      ]),
                      _: 1
                    }))
                  : _createCommentVNode("", true),
                (channelDedup.value.last_error)
                  ? (_openBlock(), _createBlock(_component_VAlert, {
                      key: 1,
                      type: "warning",
                      variant: "tonal",
                      density: "compact"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(channelDedup.value.last_error), 1)
                      ]),
                      _: 1
                    }))
                  : _createCommentVNode("", true),
                _createVNode(_component_VTabs, {
                  modelValue: approvalTab.value,
                  "onUpdate:modelValue": _cache[42] || (_cache[42] = $event => ((approvalTab).value = $event)),
                  density: "compact"
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VTab, { value: "requests" }, {
                      default: _withCtx(() => [...(_cache[121] || (_cache[121] = [
                        _createTextVNode("本机下载申请", -1)
                      ]))]),
                      _: 1
                    }),
                    (sharedRecordsHost.value)
                      ? (_openBlock(), _createBlock(_component_VTab, {
                          key: 0,
                          value: "records"
                        }, {
                          default: _withCtx(() => [...(_cache[122] || (_cache[122] = [
                            _createTextVNode("共享下载记录", -1)
                          ]))]),
                          _: 1
                        }))
                      : _createCommentVNode("", true)
                  ]),
                  _: 1
                }, 8, ["modelValue"]),
                _createElementVNode("div", _hoisted_70, [
                  (channelDedupDialog.value)
                    ? (_openBlock(), _createBlock(SharedSettingsPanel, {
                        key: 0,
                        ref_key: "sharedRecordsPanel",
                        ref: sharedRecordsPanel,
                        api: __props.api,
                        "plugin-base": pluginBase.value,
                        "record-tab": approvalTab.value,
                        "hide-priority-filter-records": status.value.hide_priority_filter_records,
                        onHostChange: _cache[43] || (_cache[43] = $event => (sharedRecordsHost.value = $event)),
                        onLoadingChange: _cache[44] || (_cache[44] = $event => (sharedRecordsLoading.value = $event))
                      }, null, 8, ["api", "plugin-base", "record-tab", "hide-priority-filter-records"]))
                    : _createCommentVNode("", true)
                ])
              ]),
              _: 1
            })
          ]),
          _: 1
        })
      ]),
      _: 1
    }, 8, ["modelValue", "width", "max-width", "height", "fullscreen"]),
    _createVNode(_component_VDialog, {
      modelValue: deleteDialog.value,
      "onUpdate:modelValue": _cache[47] || (_cache[47] = $event => ((deleteDialog).value = $event)),
      "max-width": "28rem"
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VCard, { title: "删除刷流任务" }, {
          default: _withCtx(() => [
            _createVNode(_component_VCardText, null, {
              default: _withCtx(() => [
                _createTextVNode("确认删除“" + _toDisplayString(selectedTask.value?.name) + "”？存在活跃种子时不会执行删除。", 1)
              ]),
              _: 1
            }),
            _createVNode(_component_VCardActions, null, {
              default: _withCtx(() => [
                _createVNode(_component_VSpacer),
                _createVNode(_component_VBtn, {
                  variant: "text",
                  onClick: _cache[46] || (_cache[46] = $event => (deleteDialog.value = false))
                }, {
                  default: _withCtx(() => [...(_cache[123] || (_cache[123] = [
                    _createTextVNode("取消", -1)
                  ]))]),
                  _: 1
                }),
                _createVNode(_component_VBtn, {
                  color: "error",
                  variant: "flat",
                  loading: saving.value,
                  onClick: confirmDeleteTask
                }, {
                  default: _withCtx(() => [...(_cache[124] || (_cache[124] = [
                    _createTextVNode("删除", -1)
                  ]))]),
                  _: 1
                }, 8, ["loading"])
              ]),
              _: 1
            })
          ]),
          _: 1
        })
      ]),
      _: 1
    }, 8, ["modelValue"]),
    _createVNode(_component_VDialog, {
      modelValue: clearDialog.value,
      "onUpdate:modelValue": _cache[49] || (_cache[49] = $event => ((clearDialog).value = $event)),
      "max-width": "28rem"
    }, {
      default: _withCtx(() => [
        _createVNode(_component_VCard, { title: "清除任务数据" }, {
          default: _withCtx(() => [
            _createVNode(_component_VCardText, null, {
              default: _withCtx(() => [...(_cache[125] || (_cache[125] = [
                _createTextVNode("将清除当前任务的统计、运行诊断、托管和归档记录，下载器内的种子与文件不会删除。", -1)
              ]))]),
              _: 1
            }),
            _createVNode(_component_VCardActions, null, {
              default: _withCtx(() => [
                _createVNode(_component_VSpacer),
                _createVNode(_component_VBtn, {
                  variant: "text",
                  onClick: _cache[48] || (_cache[48] = $event => (clearDialog.value = false))
                }, {
                  default: _withCtx(() => [...(_cache[126] || (_cache[126] = [
                    _createTextVNode("取消", -1)
                  ]))]),
                  _: 1
                }),
                _createVNode(_component_VBtn, {
                  color: "warning",
                  variant: "flat",
                  loading: saving.value,
                  onClick: confirmClearTask
                }, {
                  default: _withCtx(() => [...(_cache[127] || (_cache[127] = [
                    _createTextVNode("清除", -1)
                  ]))]),
                  _: 1
                }, 8, ["loading"])
              ]),
              _: 1
            })
          ]),
          _: 1
        })
      ]),
      _: 1
    }, 8, ["modelValue"])
  ], 2))
}
}

};
const ResourceFlowWorkbench = /*#__PURE__*/_export_sfc(_sfc_main, [['__scopeId',"data-v-4511285a"]]);

export { ResourceFlowWorkbench as R };
