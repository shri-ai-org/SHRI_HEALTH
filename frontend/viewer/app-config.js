/** @type {AppTypes.Config} */
// Shri Health: the doctors' portal's image viewer (D132), OHIF under <base path>/clinician/viewer/.
//
// It opens one study: ?imagingStudyId=<the chart's imaging study ID>&StudyInstanceUIDs=<its UID>,
// both opaque IDs (D13). Its only data source is our API's DICOMweb proxy for that study,
// /api/v1/imaging-studies/{imagingStudyId}/dicomweb, on the same origin and with the doctors'
// portal's session; the API applies the chart check and audits the study opened (D132), so the
// viewer adds nothing to either. No study list, no local files, no URL-driven data sources,
// customizations or configuration (all off, as in OHIF's own secure default).
(function () {
  var UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  var id = new URLSearchParams(window.location.search).get('imagingStudyId') || '';
  var path = window.location.pathname;
  var at = path.indexOf('/clinician/viewer');
  var base = at > 0 ? path.slice(0, at) : '';
  // An invalid ID still gets a root, which the API answers with 404, so the viewer shows its
  // own "study not found" instead of reading anything else.
  var root = base + '/api/v1/imaging-studies/' + (UUID.test(id) ? id.toLowerCase() : 'not-a-study') + '/dicomweb';

  window.config = {
    name: 'shri-health',
    routerBasename: null,
    extensions: [],
    modes: [],
    showStudyList: false,
    maxNumberOfWebWorkers: 3,
    showWarningMessageForCrossOrigin: false,
    showCPUFallbackMessage: true,
    showLoadingIndicator: true,
    strictZSpacingForVolumeViewport: true,
    allowMultiSelectExport: false,
    showErrorDetails: 'production',
    // A study's AI outline (a DICOM SEG, "research use only") opens straight away when chosen,
    // without OHIF's "open this segmentation?" prompt; the eye in the Segmentation panel hides it.
    disableConfirmationPrompts: true,
    maxNumRequests: { interaction: 100, thumbnail: 5, prefetch: 10 },
    customizationService: {
      global: {
        // No first-run tour: clinicians open a study from the chart, not from OHIF's own pages.
        'ohif.tours': { $set: [] },
        // No AI runs in the browser: the labelmap tools that run a model here (marker-guided
        // labelmap and slice propagation, @cornerstonejs/ai with onnxruntime) are left off the
        // segmentation toolbox, and the build ships no model runtime (build.sh). AI outlines come
        // only from the research container (D133), as a "research use only" DICOM SEG.
        'cornerstone.segmentationToolbarSections': {
          LabelMapTools: { $set: ['BrushTools', 'ClickSegment', 'Shapes', 'LabelMapEditWithContour'] },
        },
        // CT presets for head imaging first (provisional, Vimal to confirm; the clinical
        // advisors may change them). Other modalities keep OHIF's presets.
        'cornerstone.windowLevelPresets': {
          $merge: {
            CT: [
              { id: 'ct-brain', description: 'Brain', window: '80', level: '40' },
              { id: 'ct-subdural', description: 'Subdural', window: '200', level: '75' },
              { id: 'ct-stroke', description: 'Stroke', window: '40', level: '40' },
              { id: 'ct-bone', description: 'Bone', window: '2800', level: '600' },
              { id: 'ct-soft-tissue', description: 'Soft tissue', window: '400', level: '40' },
              { id: 'ct-lung', description: 'Lung', window: '1500', level: '-600' },
            ],
          },
        },
      },
    },
    defaultDataSourceName: 'shri',
    dataSources: [
      {
        namespace: '@ohif/extension-default.dataSourcesModule.dicomweb',
        sourceName: 'shri',
        configuration: {
          friendlyName: 'Shri Health',
          name: 'shri',
          wadoUriRoot: root,
          qidoRoot: root,
          wadoRoot: root,
          qidoSupportsIncludeField: false,
          imageRendering: 'wadors',
          thumbnailRendering: 'wadors',
          enableStudyLazyLoad: true,
          supportsFuzzyMatching: false,
          supportsWildcard: false,
          staticWado: true,
          // The proxy serves study and series searches, series metadata and frames only:
          // no whole-instance or bulk-data reads, so an AI outline (DICOM SEG) loads frame by frame.
          bulkDataURI: { enabled: false },
          loadMultiframeAsPart10: false,
          omitQuotationForMultipartRequest: true,
        },
      },
    ],
  };
})();
